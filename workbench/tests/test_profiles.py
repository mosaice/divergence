import unittest

from divergence import profiles

from tests.helpers import SRC  # noqa: F401


class ProfileRegistryTest(unittest.TestCase):
    def test_names_and_get(self):
        self.assertEqual(profiles.names(), ["auto", "py", "rs", "ts"])
        self.assertEqual(profiles.get("ts").name, "ts")
        self.assertEqual(profiles.get("py").name, "py")
        self.assertEqual(profiles.get("rs").name, "rs")
        self.assertEqual(profiles.get(None).name, "auto")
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

    def test_scan_signature_skips_multiline_comment_and_template(self):
        lines = ["function f(/* ", "  a: number {", "*/) {", "  return 1;", "}"]
        r, c = self.p.scan_signature(lines, 0, len(lines))
        self.assertEqual((r, c), (2, 4))
        lines2 = ["function f(a = `hello", "{world}`) {", "  return 1;", "}"]
        r2, c2 = self.p.scan_signature(lines2, 0, len(lines2))
        self.assertEqual((r2, c2), (1, 10))


class PyProfileTest(unittest.TestCase):
    def setUp(self):
        self.p = profiles.get("py")

    def test_type_decl_class(self):
        self.assertEqual(self.p.type_decl("class Row:"), ("class", "Row"))
        self.assertEqual(self.p.type_decl("  class Config(object):"), ("class", "Config"))
        self.assertEqual(self.p.type_decl("class Plain(Base, Meta):"), ("class", "Plain"))
        self.assertEqual(self.p.type_decl("def row_height_px(row: Row) -> int:"), (None, None))
        self.assertEqual(self.p.type_decl(""), (None, None))
        self.assertEqual(self.p.type_decl(None), (None, None))

    def test_scan_signature_colon(self):
        lines = ["def f(a: dict[str, int]) -> None:"]
        r, c = self.p.scan_signature(lines, 0, 1)
        self.assertEqual((r, c), (0, lines[0].rindex(":")))

        lines = ["class Row(Base):"]
        r, c = self.p.scan_signature(lines, 0, 1)
        self.assertEqual(lines[r][c], ":")

        # 括号 / 方括号 / 花括号 / 字符串 / 注释里的冒号不算签名结束
        lines = ["def f(a=(1, 2), b: dict[str, int] = {'x': 1}, c='a:b') -> None:  # :"]
        r, c = self.p.scan_signature(lines, 0, 1)
        self.assertEqual((r, c), (0, lines[0].index("None:") + len("None")))

    def test_scan_signature_multiline(self):
        lines = ["def f(", "    a: int,", "    b: str,", ") -> None:", "    return None"]
        r, c = self.p.scan_signature(lines, 0, len(lines))
        self.assertEqual(r, 3)
        self.assertEqual(lines[r][c], ":")

        # 扫不到冒号：返回最后一行末尾
        lines = ["def broken("]
        r, c = self.p.scan_signature(lines, 0, 1)
        self.assertEqual((r, c), (0, len(lines[0])))

    def test_scan_signature_skips_multiline_triple_quote(self):
        lines = ['def f(a="""', '):', '"""):', "    pass"]
        r, c = self.p.scan_signature(lines, 0, len(lines))
        self.assertEqual((r, c), (2, 4))


if __name__ == "__main__":
    unittest.main()
