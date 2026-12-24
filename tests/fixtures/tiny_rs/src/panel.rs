use crate::types::Row;

/* outer /* nested comment */ still comment */
pub fn row_height_px<'a>(row: &Row<'a>) -> f64 {
    let rate = if row.region == r#"CN"# { 0.13_f64 } else { 0.08_f64 };
    row.height_twips * rate
}
