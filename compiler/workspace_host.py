"""compiler/workspace_host.py | Check the shared buffer and retained products.

See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import re
import subprocess

import model
import ordinary
import workspace as ws


class WorkspaceChecks:
    def test_workspace_charges_in_stage_zero_assembly(self):
        # Read the seed layout, independent of host C padding and alignment.
        asm, _ = self.invoke("cc", self.source.read_bytes(), 448*1024)
        arrays = {name: int(size) for name, size in
                  re.findall(rb"(?m)^(\w+):\n .zero (\d+)$", asm)}
        for row, size in (
                (b"workspace", ws.SPACE), (b"diagnostics", 4096),
                (b"TOKEN_ARROW TOKEN_LOGICAL_AND TOKEN_LESS_EQUAL TOKEN_EQUAL "
                 b"TOKEN_GREATER_EQUAL TOKEN_LOGICAL_OR TOKEN_SHIFT_LEFT TOKEN_SHIFT_RIGHT "
                 b"OP_LESS OP_LESS_EQUAL OP_GREATER OP_GREATER_EQUAL OP_EQUAL "
                 b"OP_LOGICAL_AND OP_LOGICAL_OR OP_SHIFT_LEFT OP_SHIFT_RIGHT OP_BIT_AND", 72),
                (b"digits length used logged error bad", 34),
                (b"pos start token number number_type", 20),
                (b"file_begin limit line_head file_row headers visits", 24),
                (b"files", 432),
                (b"type_names aliases", 260),
                (b"records tags fields constants objects bss_bytes", 3220),
                (b"names spellings results params linkage", 2048),
                (b"body depth", 32),
                (b"op type origin arg right other", 4352),
                (b"local_names base_slot width cell_type ready", 360)):
            self.assertEqual(sum(arrays.pop(name) for name in row.split()), size)
        self.assertFalse(arrays)

    def test_inventory_code_and_positions(self):
        previous = None
        for groups, source in ws.cases():
            with self.subTest(size=len(source)):
                text, log = self.invoke("bootstrap", source, 32768)
                ws.check_code(groups, text)
                self.assertIn(b"source=%d assembly=%d peak_nodes=64" % (len(source), len(text)), log)
                self.assertEqual(model.run(text)[0], ws.answer(groups))
                self.assertIn(b"ret i64 %d" % ws.answer(groups), self.clang_ir(source))
                product = text, self.image(text)
                if groups == 8:
                    if previous:
                        self.assertEqual(product, previous)
                    previous = product
                else:
                    self.assertGreater(len(source), ws.TARGET)
                    marked, _ = self.invoke("bootstrap", ordinary.REQUEST + source, 32768)
                    self.assertEqual(marked, b".role program\n" + text)
                    self.invoke("as", marked, 16384)
                    # Poison the cursor before running the direct IR observer.
                    seen = subprocess.check_output([self.work / "check-ir", "--inventory", source])
                    self.assertEqual(seen, text)

    def test_workspace_failure_and_retry_in_one_process(self):
        fit = ws.fit()
        text, log = self.invoke("bootstrap", fit, 32768)
        self.assertEqual(len(fit) + len(text), ws.SPACE)
        saved = self.image(text)
        args = [self.work / "check-ir", "32768,4096", fit]
        messages = log + b"exit 0\n"
        for _, source, at, why in ws.refusals():
            message = f"byte {at} - {why}\r\n".encode()
            self.assertEqual(self.invoke("bootstrap", source, 32768, 4096, 1), (b"", message))
            args.extend(["32768,4096", source])
            messages += message + b"exit 1\n"
        args.extend([f"{len(text)-1},4096", fit, f"{len(text)},{len(log)}", fit])
        messages += b"byte %d - output full\r\nexit 1\n" % len(fit)
        observed = subprocess.run(args, capture_output=True, timeout=10, check=True)
        self.assertEqual(observed.stderr, messages + log + b"exit 0\n")
        self.assertEqual(observed.stdout, text + text[:-1] + text)
        self.assertEqual(self.image(observed.stdout[-len(text):]), saved)
