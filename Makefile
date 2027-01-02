# Cross-build the Stage 0 experiments. See README.md for prerequisites.
# Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
MD_CORE ?= ../Core
PYTHON ?= python3
CLANG ?= clang
export MD_CORE

.PHONY: build test
build:
	$(PYTHON) -B experiments/cc65/build.py

test:
	$(PYTHON) -B experiments/cc65/test_build.py

# One invocation shares test-bootstrap-capacity across all three tools.
# The two Q35 qualifications use separate pinned checkouts and real guests.
.PHONY: test-host
test-host: test test-stream-compiler test-assembler test-linker \
           test-bootstrap-compiler test-bootstrap-assembler test-bootstrap-linker test-compiler

.PHONY: assembler test-assembler test-bootstrap-assembler
assembler:
	$(PYTHON) -B experiments/as/build_as.py

test-assembler:
	$(PYTHON) -B experiments/as/test_as.py

test-bootstrap-assembler: test-bootstrap-capacity
	$(PYTHON) -B experiments/as/test_bootstrap.py

.PHONY: linker test-linker
linker:
	$(PYTHON) -B experiments/ld/build_ld.py

test-linker:
	$(PYTHON) -B experiments/ld/test_ld.py

.PHONY: test-bootstrap-linker
test-bootstrap-linker: test-bootstrap-capacity
	$(PYTHON) -B experiments/ld/test_bootstrap.py

.PHONY: stream-compiler test-stream-compiler test-bootstrap-compiler
stream-compiler:
	$(PYTHON) -B experiments/ccstream/build_cc.py

test-stream-compiler:
	$(PYTHON) -B experiments/ccstream/test_cc.py

.PHONY: test-bootstrap-capacity
test-bootstrap-capacity:
	$(PYTHON) -B experiments/ccstream/test_capacity.py

test-bootstrap-compiler: test-bootstrap-capacity
	$(PYTHON) -B experiments/ccstream/test_bootstrap.py

.PHONY: tinycc-trial test-tinycc-trial
tinycc-trial:
	$(PYTHON) -B experiments/ld-trial/build_tinycc.py "$(TINYCC)" .build/ld-trial/md-tcc

test-tinycc-trial:
	TINYCC="$(TINYCC)" $(PYTHON) -B experiments/ld-trial/test_tinycc.py

.PHONY: compiler-source compiler-full-source compiler-host test-compiler-entry test-compiler
compiler-source:
	$(PYTHON) -B compiler/source_parts.py

compiler-full-source:
	$(PYTHON) -B compiler/full_parts.py

compiler-host:
	$(PYTHON) -B compiler/host.py --clang "$(CLANG)" -o .build/compiler-host/CC

test-compiler-entry: compiler-host
	$(PYTHON) -B compiler/test_source_entry.py

test-compiler: test-compiler-entry test-compiler-guest test-compiler-tools test-compiler-guest-repeat
	$(PYTHON) -B compiler/test_source_parts.py
	$(PYTHON) -B compiler/test_compiler.py

.PHONY: compiler-linux compiler-scale test-compiler-linux test-compiler-preprocessor test-compiler-scale test-compiler-full-preprocess
compiler-linux:
	$(PYTHON) -B compiler/linux.py --clang "$(CLANG)" -o .build/compiler-linux/witness compiler/witness.c

compiler-scale:
	$(PYTHON) -B compiler/scale.py --clang "$(CLANG)" \
		--output .build/compiler-scale/program .build/compiler-scale/sources

test-compiler-scale:
	CLANG="$(CLANG)" $(PYTHON) -B compiler/test_scale.py

test-compiler-linux: test-compiler-preprocessor test-compiler-scale test-compiler-full-preprocess
	CLANG="$(CLANG)" $(PYTHON) -B compiler/test_linux.py

test-compiler-preprocessor:
	CLANG="$(CLANG)" $(PYTHON) -B compiler/test_preprocessor.py

test-compiler-full-preprocess:
	CLANG="$(CLANG)" $(PYTHON) -B compiler/test_full_preprocess.py

.PHONY: compiler-selfhost test-compiler-selfhost
compiler-selfhost:
	$(PYTHON) -B compiler/selfhost.py build --clang "$(CLANG)" -o .build/compiler-selfhost/CC

test-compiler-selfhost:
	CLANG="$(CLANG)" $(PYTHON) -B compiler/test_selfhost.py

GUEST_LINUX_CC ?= .build/compiler-rebuild/generation-3/CC
GUEST_LINUX_REPORT ?=
GUEST_CC ?= .build/compiler-guest/CC.EXE
GUEST_CC_REPORT ?=
GUEST_EVIDENCE ?= .build/compiler-guest-evidence

.PHONY: compiler-guest test-compiler-guest compiler-guest-q35 compare-compiler-guest
compiler-guest:
	$(PYTHON) -B compiler/guest_seed.py --compiler "$(GUEST_LINUX_CC)" \
		--compiler-report "$(GUEST_LINUX_REPORT)" --core "$(CORE)" -o "$(GUEST_CC)"

test-compiler-guest:
	CLANG="$(CLANG)" $(PYTHON) -B compiler/test_guest_seed.py

compiler-guest-q35:
	PYTHONPATH="$(abspath $(CORE))" $(PYTHON) -Bu compiler/guest_q35.py \
		--seed-buildchain "$(STAGE0)" --compiler "$(GUEST_CC)" \
		--compiler-report "$(GUEST_CC_REPORT)" --evidence-root "$(GUEST_EVIDENCE)" \
		$(COMPILER_GUEST_ARGS)

compare-compiler-guest:
	$(PYTHON) -B compiler/compare_guest.py "$(GUEST_QEMU10_REPORT)" "$(GUEST_QEMU11_REPORT)"

GUEST_REPEAT_CC ?= $(GUEST_CC)
GUEST_REPEAT_CC_REPORT ?= $(GUEST_CC_REPORT)
COMPILER_AS ?= .build/compiler-as/COMPILER-AS.EXE
COMPILER_AS_MANIFEST ?= .build/compiler-as/manifest.json
COMPILER_LD ?= .build/compiler-ld/COMPILER-LD.EXE
COMPILER_LD_MANIFEST ?= .build/compiler-ld/manifest.json
GUEST_REPEAT_EVIDENCE ?= .build/compiler-repeat-evidence

.PHONY: test-compiler-guest-repeat compiler-guest-repeat-q35 compare-compiler-guest-repeat
test-compiler-guest-repeat:
	PYTHONPATH="$(abspath $(CORE))" $(PYTHON) -B compiler/test_guest_repeat.py

compiler-guest-repeat-q35: compiler-tools
	PYTHONPATH="$(abspath $(CORE))" $(PYTHON) -Bu compiler/guest_repeat.py \
		--compiler "$(GUEST_REPEAT_CC)" --compiler-report "$(GUEST_REPEAT_CC_REPORT)" \
		--assembler "$(COMPILER_AS)" --assembler-manifest "$(COMPILER_AS_MANIFEST)" \
		--linker "$(COMPILER_LD)" --linker-manifest "$(COMPILER_LD_MANIFEST)" \
		--evidence-root "$(GUEST_REPEAT_EVIDENCE)" $(COMPILER_GUEST_REPEAT_ARGS)

compare-compiler-guest-repeat:
	$(PYTHON) -B compiler/compare_guest_repeat.py \
		"$(GUEST_REPEAT_QEMU10_REPORT)" "$(GUEST_REPEAT_QEMU11_REPORT)"

.PHONY: compiler-tools compiler-assembler compiler-linker test-compiler-tools
compiler-tools: compiler-assembler compiler-linker

compiler-assembler:
	$(PYTHON) -B compiler/build_compiler_as.py

compiler-linker:
	$(PYTHON) -B compiler/build_compiler_ld.py

test-compiler-tools:
	CLANG="$(CLANG)" $(PYTHON) -B compiler/test_guest_tools.py

REBUILD_CC ?= .build/compiler-rebuild/inputs/CC
REBUILD_STREAM_OBJECT ?= .build/compiler-rebuild/inputs/system.o
REBUILD_SOURCE_DIR ?= compiler
REBUILD_OUTPUT ?= .build/compiler-rebuild/CC

.PHONY: compiler-rebuild test-compiler-rebuild
compiler-rebuild:
	$(PYTHON) -B compiler/rebuild.py --clang "$(CLANG)" --compiler "$(REBUILD_CC)" \
		--source-dir "$(REBUILD_SOURCE_DIR)" --stream-object "$(REBUILD_STREAM_OBJECT)" \
		-o "$(REBUILD_OUTPUT)"

test-compiler-rebuild:
	CLANG="$(CLANG)" $(PYTHON) -B compiler/test_rebuild.py

CORE ?= ../Core
STAGE0 ?= ../Buildchain-reviewed
.PHONY: compiler-q35
compiler-q35:
	PYTHONPATH="$(abspath $(CORE))" $(PYTHON) -Bu compiler/q35.py --buildchain "$(STAGE0)" $(COMPILER_ARGS)
