//! 双语 CLI 语言检测与文案选择（支持 `--lang en|zh`、`DV_LANG`、`LC_ALL`/`LC_MESSAGES`/`LANG`）。

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Lang {
    En,
    Zh,
}

impl Lang {
    pub fn parse(raw: &str) -> Result<Self, String> {
        let low = raw.trim().to_ascii_lowercase();
        match low.as_str() {
            "en" | "en-us" | "en_us" | "en-gb" | "en_gb" => Ok(Self::En),
            "zh" | "zh-cn" | "zh_cn" | "zh-tw" | "zh_tw" | "zh-hans" | "zh-hant" => Ok(Self::Zh),
            other => Err(format!("unsupported language: {other} (expected en or zh)")),
        }
    }

    pub fn detect(cli_override: Option<&str>) -> Result<Self, String> {
        if let Some(raw) = cli_override {
            return Self::parse(raw);
        }
        if let Ok(val) = std::env::var("DV_LANG") {
            let trimmed = val.trim();
            if !trimmed.is_empty() {
                return Self::parse(trimmed);
            }
        }
        for key in ["LC_ALL", "LC_MESSAGES", "LANG"] {
            if let Ok(val) = std::env::var(key) {
                let low = val.trim().to_ascii_lowercase();
                if low.is_empty() {
                    continue;
                }
                if low.starts_with("zh") {
                    return Ok(Self::Zh);
                }
                return Ok(Self::En);
            }
        }
        Ok(Self::En)
    }

    pub fn is_zh(self) -> bool {
        matches!(self, Self::Zh)
    }

    pub fn pick<'a>(self, en: &'a str, zh: &'a str) -> &'a str {
        if self.is_zh() {
            zh
        } else {
            en
        }
    }
}

#[cfg(test)]
mod tests {
    use super::Lang;

    #[test]
    fn parse_accepts_en_and_zh_variants() {
        assert_eq!(Lang::parse("en"), Ok(Lang::En));
        assert_eq!(Lang::parse("EN-US"), Ok(Lang::En));
        assert_eq!(Lang::parse("zh"), Ok(Lang::Zh));
        assert_eq!(Lang::parse("zh-CN"), Ok(Lang::Zh));
        assert_eq!(Lang::parse("zh_TW"), Ok(Lang::Zh));
        assert!(Lang::parse("fr").is_err());
    }

    #[test]
    fn pick_selects_matching_language() {
        assert_eq!(Lang::En.pick("hello", "你好"), "hello");
        assert_eq!(Lang::Zh.pick("hello", "你好"), "你好");
    }
}
