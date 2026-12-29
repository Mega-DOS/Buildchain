// experiments/ld-trial/tinycc.c | Host-only symbolic backend for the LD trial.
// See README.md. Built with the external TinyCC 0.9.28rc source and its
// own licence. Original experiment by Mega-DOS contributors and OpenAI Codex.
#define USING_GLOBALS
#include "tcc.h"

// Keep text private until the whole translation has succeeded. No ELF
// serialization, disassembly or rewriting of previously encoded bytes.
static char assembly[128 * 1024];
static size_t used;
static int entries;
enum { OBJECTS = 64 };
static struct object { unsigned section, offset, size; } objects[OBJECTS];
static unsigned object_count;
static size_t frame_at;
enum { FRAME_LIMIT = 96, EDGES = 1024 };
static struct edge { int next, target; } jumps[EDGES + 1];
static int edges;

static void emit_text(const char *fmt, ...) {
    if (nocode_wanted) return;
    va_list args;
    va_start(args, fmt);
    int n = vsnprintf(assembly + used, sizeof assembly - used, fmt, args);
    va_end(args);
    if (n < 0 || (size_t)n >= sizeof assembly - used) tcc_error("text limit");
    used += n;
    ind = used; // A position in the listing, never a machine-code offset.
}

// The parser links forward edges and saves the position of backward
// targets. Zero terminates a list. Resolve both kinds before publishing.
ST_FUNC void gsym_addr(int t, int at) {
    while (t) {
        if (t < 1 || t > edges || jumps[t].target >= 0 || at < 0 || (size_t)at > used)
            tcc_error("bad symbolic jump");
        jumps[t].target = at;
        t = jumps[t].next;
    }
}

ST_FUNC int gjmp_append(int n, int t) {
    if (!n) return t;
    int last = n;
    while (jumps[last].next) last = jumps[last].next;
    jumps[last].next = t;
    return n;
}

static int branch_text(const char *op, int next) {
    if (nocode_wanted) return next;
    if (edges == EDGES) tcc_error("jump limit");
    jumps[++edges] = (struct edge){next, -1};
    emit_text(" %s .L%d\n", op, edges);
    return edges;
}

int gjmp(int t) { return branch_text("jmp", t); }
void gjmp_addr(int at) { gsym_addr(gjmp(0), at); }

ST_FUNC int gjmp_cond(int op, int t) {
    const char *name = op == TOK_EQ ? "je" : op == TOK_NE ? "jne" :
                       op == TOK_ULT ? "jb" : op == TOK_UGE ? "jae" :
                       op == TOK_ULE ? "jbe" : op == TOK_UGT ? "ja" :
                       op == TOK_LT ? "jl" : op == TOK_GE ? "jge" :
                       op == TOK_LE ? "jle" : op == TOK_GT ? "jg" : NULL;
    if (!name) tcc_error("unsupported condition");
    return branch_text(name, t);
}

static const char *register_name(int r, int low, int line) {
    static const char *const names[][2] = {
        {"%rax", "%eax"}, {"%rcx", "%ecx"}, {"%rdx", "%edx"},
        {NULL, NULL}, {NULL, NULL}, {NULL, NULL}, {"%rsi", "%esi"}, {"%rdi", "%edi"}
    };
    if (r < 0 || r >= 8 || !names[r][0]) tcc_error("unsupported register %d at adapter line %d", r, line);
    return names[r][low];
}
#define reg_name(r, low) register_name((r), (low), __LINE__)
static const char *byte_reg_name(int r) {
    static const char *const names[] = {"%al", "%cl", "%dl", NULL, NULL, NULL, "%sil", "%dil"};
    if (r < 0 || r >= 8 || !names[r]) tcc_error("unsupported byte register");
    return names[r];
}

static void narrow(int r) {
    const char *low = reg_name(r, 1);
    emit_text(" movl %s, %s\n", low, low);
}

static int word_type(int t) {
    if ((t & VT_BTYPE) == VT_VOID) return 0;
    if ((t & VT_BTYPE) == VT_INT || (t & VT_BTYPE) == VT_BOOL) return 1;
    if ((t & VT_BTYPE) == VT_LLONG || (t & VT_BTYPE) == VT_PTR) return 0;
    tcc_error("unsupported scalar type");
    return 0;
}

void gfunc_prolog(Sym *fn) {
    int i = 0;
    loc = 0;
    if (func_old || func_var) tcc_error("expected fixed prototype");
    word_type(func_vt.t);
    if (!strcmp(funcname, "program_main")) {
        if (fn->type.t & VT_STATIC || fn->type.ref->next ||
            (func_vt.t & (VT_BTYPE | VT_LONG | VT_UNSIGNED)) != (VT_LLONG | VT_LONG))
            tcc_error("expected long program_main(void)");
        ++entries;
    }
    if (!(fn->type.t & VT_STATIC)) emit_text(".globl %s\n", funcname);
    emit_text("%s:\n pushq %%rbp\n movq %%rsp, %%rbp\n subq $16, %%rsp\n", funcname);
    frame_at = used - strlen("16, %rsp\n");
    for (Sym *p = fn->type.ref->next; p; p = p->next) {
        if (i == 3) tcc_error("at most three parameters");
        word_type(p->type.t);
        // TinyCC owns the symbols and register allocator. Map its first
        // three SysV integer registers to distinct eight-byte home slots.
        loc -= 8;
        gfunc_set_param(p, loc, 0);
        emit_text(" movq %s, %d(%%rbp)\n", reg_name(arg_regs[i++], 0), loc);
    }
}

void gfunc_epilog(void) {
    if (loc < -FRAME_LIMIT) tcc_error("trial frame exhausted");
    // Two decimal digits keep every saved label position stable.
    int frame = loc ? (15 - loc) & ~15 : 16;
    assembly[frame_at] = '0' + frame / 10;
    assembly[frame_at+1] = '0' + frame % 10;
    if (word_type(func_vt.t)) narrow(TREG_RAX);
    emit_text(" leave\n retq\n");
    ind = 0; // Keep the upstream binary text section empty.
}

// TinyCC can park a live unsigned result directly below an argument
// while it makes the next call. Its four-byte slot at -12 must not
// overwrite the home at -8, even transiently.
static int frame_slot(SValue *v, int word) {
    int size = word ? 4 : 8;
    if ((v->r & (VT_VALMASK | VT_LVAL | VT_SYM)) != (VT_LOCAL | VT_LVAL) ||
        (v->type.t & VT_BTYPE) == VT_BOOL || v->c.i < -FRAME_LIMIT || v->c.i > -size || v->c.i % size)
        tcc_error("unsupported frame slot");
    return (int)v->c.i;
}

static int byte_frame_slot(SValue *v) {
    if ((v->r & (VT_VALMASK | VT_LVAL | VT_SYM)) != (VT_LOCAL | VT_LVAL) ||
        (v->type.t & (VT_BTYPE | VT_UNSIGNED)) != (VT_BYTE | VT_UNSIGNED) ||
        v->c.i < -FRAME_LIMIT || v->c.i > -1)
        tcc_error("unsupported byte frame slot");
    return (int)v->c.i;
}

// Serialize each referenced object once. TinyCC still owns aggregate layout,
// padding and string decoding; labels make its unrelated section offsets
// irrelevant to the Stage 0 assembler.
static void object_label(Sym *s, ElfSym *e) {
    if (s->v >= SYM_FIRST_ANOM) emit_text(".Lstr%u", (unsigned)e->st_value);
    else emit_text("%s", get_tok_str(s->v, NULL));
}

static void emit_object(Sym *s, ElfSym *e) {
    for (unsigned i = 0; i < object_count; ++i)
        if (objects[i].section == e->st_shndx && objects[i].offset == e->st_value &&
            objects[i].size == e->st_size) return;
    if (object_count == OBJECTS) tcc_error("object limit");
    Section *sec = e->st_shndx == rodata_section->sh_num ? rodata_section :
                   e->st_shndx == data_section->sh_num ? data_section :
                   e->st_shndx == bss_section->sh_num ? bss_section : NULL;
    if (!sec || !e->st_size || e->st_value + e->st_size > sec->data_offset || sec->reloc)
        tcc_error("unsupported object section");
    if (s->v < SYM_FIRST_ANOM && !(s->type.t & VT_STATIC))
        tcc_error("expected static object");
    int array = (s->type.t & (VT_BTYPE | VT_ARRAY)) == (VT_PTR | VT_ARRAY);
    int elem = array ? s->type.ref->type.t : 0;
    if (sec == rodata_section) {
        if (!array || (elem & VT_BTYPE) != VT_BYTE)
            tcc_error("expected constant byte array");
    } else if (sec == data_section) {
        if (!array || (elem & VT_BTYPE) != VT_STRUCT)
            tcc_error("expected record array");
    } else if (!((array && ((elem & VT_BTYPE) == VT_PTR || (elem & VT_BTYPE) == VT_BYTE ||
                           (elem & VT_BTYPE) == VT_STRUCT)) ||
                 (!array && ((s->type.t & VT_BTYPE) == VT_INT ||
                             (s->type.t & VT_BTYPE) == VT_PTR ||
                             (s->type.t & VT_BTYPE) == VT_LLONG)))) {
        tcc_error("unsupported zero object");
    }
    objects[object_count++] = (struct object){e->st_shndx, e->st_value, e->st_size};
    emit_text(sec == rodata_section ? ".rdata\n" : sec == data_section ? ".data\n" : ".bss\n");
    object_label(s, e);
    emit_text(":\n");
    if (sec == bss_section) emit_text(" .zero %u\n", (unsigned)e->st_size);
    else for (unsigned i = 0; i < e->st_size; ++i)
        emit_text(" .byte %u\n", (unsigned)sec->data[e->st_value+i]);
    emit_text(".text\n");
}

static void symbol_address(SValue *v, int r) {
    Sym *s = v->sym;
    ElfSym *e = s ? elfsym(s) : NULL;
    if (!e || (v->r & VT_VALMASK) != VT_CONST || v->c.i < 0 ||
        (uint64_t)v->c.i > e->st_size) tcc_error("expected object symbol");
    emit_object(s, e);
    const char *dst = reg_name(r, 0);
    emit_text(" leaq ");
    object_label(s, e);
    emit_text("(%%rip), %s\n", dst);
    if (v->c.i) emit_text(" addq $%u, %s\n", (unsigned)v->c.i, dst);
    if (v->r & VT_LVAL) {
        int byte = (v->type.t & VT_BTYPE) == VT_BYTE;
        int word = byte ? 0 : word_type(v->type.t);
        unsigned width = byte ? 1 : word ? 4 : 8;
        if ((unsigned)v->c.i + width > e->st_size) tcc_error("load past object");
        if (byte) emit_text(" movzbq (%s), %s\n", dst, dst);
        else emit_text(" mov%s (%s), %s\n", word ? "l" : "q", dst, reg_name(r, word));
    }
}

void load(int r, SValue *v) {
    if (nocode_wanted) return;
    const char *dst = reg_name(r, 0);
    int src = v->r & VT_VALMASK;
    // A materialized comparison fits a register. A stored _Bool occupies
    // just one byte, so a word load could also consume adjacent fields.
    if ((v->r & VT_LVAL) && (v->type.t & VT_BTYPE) == VT_BOOL)
        tcc_error("unsupported bool load");
    if (src == VT_JMP || src == VT_JMPI) {
        int value = src & 1;
        emit_text(" movq $%d, %s\n", value, dst);
        int done = gjmp(0);
        gsym(v->c.i);
        emit_text(" movq $%d, %s\n", value ^ 1, dst);
        gsym(done);
        return;
    }
    if (src == VT_CMP) {
        // MOV leaves the flags intact. Skip the zero on a true condition.
        emit_text(" movq $1, %s\n", dst);
        int yes = gjmp_cond(v->cmp_op, 0);
        emit_text(" movq $0, %s\n", dst);
        gsym(yes);
        return;
    }
    if (v->r & VT_SYM) {
        symbol_address(v, r);
        return;
    }
    // For a register lvalue, TinyCC already added the index. The old
    // parameter offset in the value union is no longer a displacement.
    if ((v->type.t & (VT_BTYPE | VT_UNSIGNED)) == (VT_BYTE | VT_UNSIGNED) &&
        (v->r & VT_LVAL) && src < VT_CONST) {
        emit_text(" movzbq (%s), %s\n", reg_name(src, 0), dst);
        return;
    }
    if ((v->type.t & (VT_BTYPE | VT_UNSIGNED)) == (VT_BYTE | VT_UNSIGNED) &&
        (v->r & (VT_VALMASK | VT_LVAL | VT_SYM)) == (VT_LOCAL | VT_LVAL)) {
        emit_text(" movzbq %d(%%rbp), %s\n", byte_frame_slot(v), dst);
        return;
    }
    int word = word_type(v->type.t);
    if (v->r & VT_LVAL) {
        // A spill of an lvalue holds its address, even for a 32-bit field.
        if (src == VT_LLOCAL) {
            SValue address = *v;
            address.r = VT_LOCAL | VT_LVAL;
            emit_text(" movq %d(%%rbp), %s\n", frame_slot(&address, 0), dst);
            src = r;
        }
        if (src < VT_CONST) {
            emit_text(" mov%s (%s), %s\n", word ? "l" : "q", reg_name(src, 0), reg_name(r, word));
            return;
        }
        emit_text(" mov%s %d(%%rbp), %s\n", word ? "l" : "q", frame_slot(v, word), reg_name(r, word));
        return;
    } else if (src == VT_LOCAL && !(v->r & VT_LVAL)) {
        emit_text(" movq %%rbp, %s\n addq $%d, %s\n", dst, (int)v->c.i, dst);
    } else if (src == VT_CONST) {
        if (!word && (int)v->c.i != v->c.i) tcc_error("large immediate");
        emit_text(" movq $%d, %s\n", (int)v->c.i, dst);
    } else {
        emit_text(" movq %s, %s\n", reg_name(src, 0), dst);
    }
    if (word) narrow(r);
}

void store(int r, SValue *v) {
    int byte = (v->type.t & VT_BTYPE) == VT_BYTE;
    int word = byte ? 0 : word_type(v->type.t);
    int dst = v->r & VT_VALMASK;
    if ((v->type.t & VT_BTYPE) == VT_BOOL) tcc_error("unsupported bool store");
    if (v->r & VT_SYM) {
        int address = r == TREG_RCX ? TREG_RDX : TREG_RCX;
        save_reg(address);
        SValue target = *v;
        target.r &= ~VT_LVAL;
        symbol_address(&target, address);
        emit_text(" mov%s %s, (%s)\n", byte ? "b" : word ? "l" : "q",
                  byte ? byte_reg_name(r) : reg_name(r, word), reg_name(address, 0));
        return;
    }
    if (dst < VT_CONST && (v->r & VT_LVAL) && !(v->r & VT_SYM)) {
        emit_text(" mov%s %s, (%s)\n", byte ? "b" : word ? "l" : "q",
                  byte ? byte_reg_name(r) : reg_name(r, word), reg_name(dst, 0));
        return;
    }
    if (byte) {
        emit_text(" movb %s, %d(%%rbp)\n", byte_reg_name(r), byte_frame_slot(v));
        return;
    }
    emit_text(" mov%s %s, %d(%%rbp)\n", word ? "l" : "q", reg_name(r, word), frame_slot(v, word));
}

ST_FUNC void gen_cvt_csti(int t) {
    int r = gv(RC_INT);
    if ((t & (VT_BTYPE | VT_UNSIGNED)) != (VT_BYTE | VT_UNSIGNED) || r != TREG_RAX)
        tcc_error("unsupported byte cast %x", t);
    emit_text(" movzbq %%al, %%rax\n");
}

ST_FUNC void gen_cvt_sxtw(void) {
    int r = gv(RC_INT);
    emit_text(" movslq %s, %s\n", reg_name(r, 1), reg_name(r, 0));
}

void gen_opi(int op) {
    int word = word_type(vtop[-1].type.t);
    if (op == TOK_NE || op == TOK_EQ || op == TOK_ULT || op == TOK_UGE ||
        op == TOK_ULE || op == TOK_UGT || op == TOK_LT || op == TOK_GE ||
        op == TOK_LE || op == TOK_GT) {
        gv2(RC_INT, RC_INT);
        emit_text(" cmpq %s, %s\n", reg_name(vtop->r, 0), reg_name(vtop[-1].r, 0));
        --vtop;
        vset_VT_CMP(op);
        return;
    }
    if (op == TOK_UDIV && word) {
        // EDX:EAX / ECX leaves the quotient in EAX. Spill any unrelated
        // value held in EDX before replacing it with the high zero word.
        gv2(RC_RAX, RC_RCX);
        --vtop;
        save_reg(TREG_RDX);
        emit_text(" movq $0, %%rdx\n divl %%ecx\n");
        vtop->r = TREG_RAX;
    } else if (op == TOK_SHL && (vtop->r & (VT_VALMASK | VT_LVAL | VT_SYM)) == VT_CONST) {
        if ((vtop->r & (VT_VALMASK | VT_LVAL | VT_SYM)) != VT_CONST ||
            (uint64_t)vtop->c.i >= (word ? 32u : 64u)) tcc_error("expected constant shift");
        int count = vtop->c.i;
        --vtop;
        int r = gv(RC_INT);
        emit_text(" shlq $%d, %s\n", count, reg_name(r, 0));
    } else if (op == TOK_SHR) {
        gv2(RC_RAX, RC_RCX);
        --vtop;
        emit_text(" shrq %%cl, %%rax\n");
        vtop->r = TREG_RAX;
    } else if (op == '^' && (vtop->r & (VT_VALMASK | VT_LVAL | VT_SYM)) == VT_CONST &&
        (word ? (int)vtop->c.i == -1 : vtop->c.i == -1)) {
        --vtop;
        int r = gv(RC_INT);
        emit_text(" notq %s\n", reg_name(r, 0));
    } else {
        const char *mnemonic = op == '+' ? "addq" : op == '-' ? "subq" : op == '&' ? "andq" :
                               op == '|' ? "orq" : op == '*' ? "imulq" : NULL;
        if (!mnemonic) tcc_error("unsupported integer operation %d", op);
        gv2(RC_INT, RC_INT);
        emit_text(" %s %s, %s\n", mnemonic, reg_name(vtop->r, 0), reg_name(vtop[-1].r, 0));
        --vtop;
    }
    if (word) narrow(vtop->r);
}

void gfunc_call(int count) {
    if (count > 3) tcc_error("at most three arguments");
    save_regs(count);
    if (count == 3) { gv(RC_RDX); --vtop; }
    if (count >= 2) { gv(RC_RSI); --vtop; }
    if (count) { gv(RC_RDI); --vtop; }
    if ((vtop->r & (VT_VALMASK | VT_SYM | VT_LVAL)) != (VT_CONST | VT_SYM) ||
        vtop->c.i || !vtop->sym) tcc_error("direct calls only");
    emit_text(" call %s\n", get_tok_str(vtop->sym->v, NULL));
    --vtop;
}

#undef symtab_section
#undef text_section
#undef rodata_section
#undef data_section
#undef bss_section
static int all_objects_represented(TCCState *state) {
    Section *symbols_section = state->symtab_section;
    ElfSym *symbols = (ElfSym *)symbols_section->data;
    unsigned count = symbols_section->data_offset / sizeof *symbols;
    for (unsigned i = 0; i < count; ++i) {
        ElfSym *s = &symbols[i];
        if (!s->st_size || (s->st_shndx != state->rodata_section->sh_num &&
                            s->st_shndx != state->data_section->sh_num &&
                            s->st_shndx != state->bss_section->sh_num)) continue;
        int found = 0;
        for (unsigned j = 0; j < object_count; ++j)
            if (objects[j].section == s->st_shndx && objects[j].offset == s->st_value &&
                objects[j].size == s->st_size) found = 1;
        if (!found) {
            const char *name = (char *)symbols_section->link->data + s->st_name;
            if (name[0] != 'L' || name[1] != '.') return 0;
        }
    }
    return 1;
}
static int sections_valid(TCCState *state) {
    return !state->text_section->data_offset && !state->rodata_section->reloc &&
           !state->data_section->reloc && !state->bss_section->reloc &&
           all_objects_represented(state);
}
#define symtab_section tcc_state->symtab_section
#define text_section tcc_state->text_section
#define rodata_section tcc_state->rodata_section
#define data_section tcc_state->data_section
#define bss_section tcc_state->bss_section

// The driver runs outside TinyCC's parser context. Use the explicit
// state when checking that no unrepresented sections were generated.
#include "tcc.h"
int main(int argc, char **argv) {
    static char source[128 * 1024 + 1];
    size_t n = fread(source, 1, sizeof source, stdin);
    if (ferror(stdin) || n == sizeof source || memchr(source, 0, n)) return 2;
    TCCState *s1 = tcc_new();
    if (!s1) return 2;
    for (int i = 1; i < argc; ++i) tcc_add_include_path(s1, argv[i]);
    // The pinned front end predates these C23 spellings.
    tcc_define_symbol(s1, "bool", "_Bool");
    tcc_define_symbol(s1, "true", "1");
    tcc_define_symbol(s1, "false", "0");
    tcc_define_symbol(s1, "nullptr", "((void *)0)");
    int failed = tcc_set_options(s1, "-nostdlib -nostdinc -Werror") < 0 ||
                 tcc_set_output_type(s1, TCC_OUTPUT_OBJ) < 0 ||
                 tcc_compile_string(s1, source) < 0;
    if (!failed && !sections_valid(s1)) {
        fprintf(stderr, "unsupported binary or data section\n");
        failed = 1;
    }
    tcc_delete(s1);
    if (failed) return 1;
    if (entries != 1 || !used) {
        fprintf(stderr, "missing entry\n");
        return 1;
    }
    // Insert labels from right to left without shifting earlier targets.
    // A label can be shared by several jumps. Each edge gets its own name.
    for (int n = 0; n < edges; ++n) {
        int id = 0;
        for (int i = 1; i <= edges; ++i)
            if (jumps[i].target >= 0 && (!id || jumps[i].target > jumps[id].target)) id = i;
        if (!id) { fprintf(stderr, "unresolved jump\n"); return 1; }
        char label[24];
        size_t len = snprintf(label, sizeof label, ".L%d:\n", id);
        if (used + len >= sizeof assembly) { fprintf(stderr, "text limit\n"); return 1; }
        size_t at = jumps[id].target;
        memmove(assembly + at + len, assembly + at, used - at);
        memcpy(assembly + at, label, len);
        used += len;
        jumps[id].target = -1;
    }
    if (fputs(".text\n", stdout) == EOF || fwrite(assembly, 1, used, stdout) != used ||
        fflush(stdout)) return 2;
    return 0;
}
