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
static unsigned array_size;

static void emit_text(const char *fmt, ...) {
    if (nocode_wanted) return;
    va_list args;
    va_start(args, fmt);
    int n = vsnprintf(assembly + used, sizeof assembly - used, fmt, args);
    va_end(args);
    if (n < 0 || (size_t)n >= sizeof assembly - used) tcc_error("text limit");
    used += n;
}

static const char *reg_name(int r, int low) {
    static const char *const names[][2] = {
        {"%rax", "%eax"}, {"%rcx", "%ecx"}, {"%rdx", "%edx"},
        {NULL, NULL}, {NULL, NULL}, {NULL, NULL}, {"%rsi", "%esi"}, {"%rdi", "%edi"}
    };
    if (r < 0 || r >= 8 || !names[r][0]) tcc_error("unsupported register");
    return names[r][low];
}

static void narrow(int r) {
    const char *low = reg_name(r, 1);
    emit_text(" movl %s, %s\n", low, low);
}

static int word_type(int t) {
    if ((t & VT_BTYPE) == VT_INT) return 1;
    if ((t & VT_BTYPE) == VT_LLONG) return 0;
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
    for (Sym *p = fn->type.ref->next; p; p = p->next) {
        if (i == 2) tcc_error("at most two parameters");
        word_type(p->type.t);
        // TinyCC owns the symbols and register allocator. Map its first
        // two SysV integer registers to distinct eight-byte home slots.
        loc -= 8;
        gfunc_set_param(p, loc, 0);
        emit_text(" movq %s, %d(%%rbp)\n", reg_name(arg_regs[i++], 0), loc);
    }
}

void gfunc_epilog(void) {
    if (loc < -16) tcc_error("trial frame exhausted");
    if (word_type(func_vt.t)) narrow(TREG_RAX);
    emit_text(" leave\n retq\n");
}

// TinyCC can park a live unsigned result directly below an argument
// while it makes the next call. Its four-byte slot at -12 must not
// overwrite the home at -8, even transiently.
static int frame_slot(SValue *v, int word) {
    int size = word ? 4 : 8;
    if ((v->r & (VT_VALMASK | VT_LVAL | VT_SYM)) != (VT_LOCAL | VT_LVAL) ||
        v->c.i < -16 || v->c.i > -size || v->c.i % size)
        tcc_error("unsupported frame slot");
    return (int)v->c.i;
}

// Accept one complete static const byte array. Its symbol must cover
// all of .rodata, without pointers or an unrepresented second object.
static void array_address(SValue *v, const char *dst) {
    Sym *s = v->sym;
    ElfSym *e = s ? elfsym(s) : NULL;
    if (!e || e->st_shndx != rodata_section->sh_num || e->st_value ||
        !e->st_size || e->st_size != rodata_section->data_offset || rodata_section->reloc ||
        (s->type.t & (VT_BTYPE | VT_ARRAY | VT_STATIC)) != (VT_PTR | VT_ARRAY | VT_STATIC) ||
        s->type.ref->type.t != (VT_BYTE | VT_CONSTANT | VT_UNSIGNED | VT_DEFSIGN) ||
        v->c.i || (v->r & (VT_VALMASK | VT_LVAL)) != VT_CONST)
        tcc_error("expected static const byte array");
    if (!array_size) {
        array_size = e->st_size;
        emit_text(".rdata\n%s:\n", get_tok_str(s->v, NULL));
        for (unsigned i = 0; i < array_size; ++i)
            emit_text(" .byte %u\n", (unsigned)rodata_section->data[i]);
        emit_text(".text\n");
    }
    emit_text(" leaq %s(%%rip), %s\n", get_tok_str(s->v, NULL), dst);
}

void load(int r, SValue *v) {
    if (nocode_wanted) return;
    const char *dst = reg_name(r, 0);
    int src = v->r & VT_VALMASK;
    if (v->r & VT_SYM) {
        array_address(v, dst);
        return;
    }
    if ((v->type.t & (VT_BTYPE | VT_UNSIGNED)) == (VT_BYTE | VT_UNSIGNED) &&
        (v->r & VT_LVAL) && src < VT_CONST && !v->c.i) {
        emit_text(" movzbq (%s), %s\n", reg_name(src, 0), dst);
        return;
    }
    int word = word_type(v->type.t);
    if (v->r & VT_LVAL) {
        emit_text(" mov%s %d(%%rbp), %s\n", word ? "l" : "q", frame_slot(v, word), reg_name(r, word));
        return;
    } else if (src == VT_CONST) {
        if (!word && (int)v->c.i != v->c.i) tcc_error("large immediate");
        emit_text(" movq $%d, %s\n", (int)v->c.i, dst);
    } else {
        emit_text(" movq %s, %s\n", reg_name(src, 0), dst);
    }
    if (word) narrow(r);
}

void store(int r, SValue *v) {
    int word = word_type(v->type.t);
    emit_text(" mov%s %s, %d(%%rbp)\n", word ? "l" : "q", reg_name(r, word), frame_slot(v, word));
}

void gen_opi(int op) {
    int address = op == '+' && (vtop[-1].type.t & VT_BTYPE) == VT_PTR;
    int word = address ? 0 : word_type(vtop[-1].type.t);
    if (op == TOK_SHL) {
        if ((vtop->r & (VT_VALMASK | VT_LVAL | VT_SYM)) != VT_CONST ||
            (uint64_t)vtop->c.i >= (word ? 32u : 64u)) tcc_error("expected constant shift");
        int count = vtop->c.i;
        --vtop;
        int r = gv(RC_INT);
        emit_text(" shlq $%d, %s\n", count, reg_name(r, 0));
    } else if (op == '^' && (vtop->r & (VT_VALMASK | VT_LVAL | VT_SYM)) == VT_CONST &&
        (word ? (int)vtop->c.i == -1 : vtop->c.i == -1)) {
        --vtop;
        int r = gv(RC_INT);
        emit_text(" notq %s\n", reg_name(r, 0));
    } else {
        const char *mnemonic = op == '+' ? "addq" : op == '-' ? "subq" : op == '&' ? "andq" :
                               op == '|' ? "orq" : NULL;
        if (!mnemonic) tcc_error("unsupported integer operation %d", op);
        gv2(RC_INT, RC_INT);
        emit_text(" %s %s, %s\n", mnemonic, reg_name(vtop->r, 0), reg_name(vtop[-1].r, 0));
        --vtop;
    }
    if (word) narrow(vtop->r);
}

void gfunc_call(int count) {
    if (count > 2) tcc_error("at most two arguments");
    save_regs(count);
    if (count == 2) { gv(RC_RSI); --vtop; }
    if (count) { gv(RC_RDI); --vtop; }
    if ((vtop->r & (VT_VALMASK | VT_SYM | VT_LVAL)) != (VT_CONST | VT_SYM) ||
        vtop->c.i || !vtop->sym) tcc_error("direct calls only");
    emit_text(" call %s\n", get_tok_str(vtop->sym->v, NULL));
    --vtop;
}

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
    int failed = tcc_set_options(s1, "-nostdlib -nostdinc -Werror") < 0 ||
                 tcc_set_output_type(s1, TCC_OUTPUT_OBJ) < 0 ||
                 tcc_compile_string(s1, source) < 0;
    if (!failed && (text_section->data_offset || data_section->data_offset ||
                    bss_section->data_offset || rodata_section->reloc ||
                    rodata_section->data_offset != array_size)) {
        fprintf(stderr, "unsupported binary or data section\n");
        failed = 1;
    }
    tcc_delete(s1);
    if (failed) return 1;
    if (entries != 1 || !used) {
        fprintf(stderr, "missing entry\n");
        return 1;
    }
    if (fputs(".text\n", stdout) == EOF || fwrite(assembly, 1, used, stdout) != used ||
        fflush(stdout)) return 2;
    return 0;
}
