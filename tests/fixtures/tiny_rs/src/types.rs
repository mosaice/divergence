#[derive(Debug, Clone)]
pub struct Row<'a> {
    pub label: &'a str,
    pub height_twips: f64,
    pub region: &'a str,
}
