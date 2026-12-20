import unittest

from tests.helpers import SRC  # noqa: F401

from divergence import profiles


class ProfileRegistryTest(unittest.TestCase):
    def test_names_and_get(self):
        self.assertEqual(profiles.names(), ["ts"])
        self.assertEqual(profiles.get("ts").name, "ts")
        self.assertEqual(profiles.get(None).name, "ts")
        with self.assertRaises(profiles.ProfileError) as ctx:
            profiles.get("cobol")
        self.assertIn("ts", str(ctx.exception))

    def test_base_profile_defaults(self):
        p = profiles.Profile()
        self.assertEqual(p.type_decl("export interface X {"), (None, None))
        with self.assertRaises(NotImplementedError):
            p.scan_signature(["x {"], 0, 1)


class TsProfileTest(unittest.TestCase):
    def setUp(self):
        self.p = profiles.get("ts")

    def test_type_decl_recognized(self):
        cases = {
            "export interface Row {": ("interface", "Row"),
            "interface Row {": ("interface", "Row"),
            "export type Kind = \"a\" | \"b\";": ("type", "Kind"),
            "  export enum Color {": ("enum", "Color"),
            "class Foo extends Bar {": ("class", "Foo"),
            "export default abstract class Baz {": ("class", "Baz"),
            "export declare const x: number;": (None, None),
        }
        for line, want in cases.items():
            self.assertEqual(self.p.type_decl(line), want, line)
        self.assertEqual(self.p.type_decl(""), (None, None))
        self.assertEqual(self.p.type_decl(None), (None, None))
        self.assertEqual(self.p.type_decl("const value = compute();"), (None, None))

    def test_scan_signature_stops_at_body(self):
        lines = ["export function f(a: number): void {"]
        self.assertEqual(self.p.scan_signature(lines, 0, 1), (0, lines[0].index("{")))

    def test_scan_signature_ignores_braces_in_strings_and_comments(self):
        lines = ['export function f(a = "{", b = "}") {  // {']
        row, col = self.p.scan_signature(lines, 0, 1)
        self.assertEqual(row, 0)
        self.assertEqual(lines[0][col], "{")
        self.assertGreater(col, lines[0].index('"{"'))

        lines2 = ["export function g(o = { a: 1 }) {"]
        row2, col2 = self.p.scan_signature(lines2, 0, 1)
        self.assertEqual(lines2[row2][col2], "{")
        self.assertGreater(col2, lines2[0].index("})"))   # 括号里的对象字面量不算

    def test_scan_signature_arrow_and_semicolon(self):
        arrow = ["const f = (a: number) => a + 1;"]
        r, c = self.p.scan_signature(arrow, 0, 1)
        self.assertEqual(arrow[r][c], "=")

        decl = ["declare const x: number;"]
        r, c = self.p.scan_signature(decl, 0, 1)
        self.assertEqual(decl[r][c], ";")

        block_comment = ["const v = /* } { */ fn(a);"]
        r, c = self.p.scan_signature(block_comment, 0, 1)
        self.assertEqual(block_comment[r][c], ";")

    def test_scan_signature_multiline_and_unterminated(self):
        lines = ["export function g(", "  a: number,", "): Promise<void> {"]
        r, c = self.p.scan_signature(lines, 0, len(lines))
        self.assertEqual(r, 2)
        self.assertEqual(lines[r][c], "{")

        # 扫到末尾都没有终止符：返回最后一行的末尾
        lines2 = ["const x = (1 + 2"]
        r, c = self.p.scan_signature(lines2, 0, 1)
        self.assertEqual((r, c), (0, len(lines2[0])))

        # 嵌套括号/方括号里的 { 不算
        lines3 = ["const fn = make({ a: 1 })[0];"]
        r, c = self.p.scan_signature(lines3, 0, 1)
        self.assertEqual(lines3[r][c], ";")


if __name__ == "__main__":
    unittest.main()
