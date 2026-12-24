use crate::types::Row;

pub fn row_height_px<'a>(row: &Row<'a>) -> f64 {
    let rate = if row.region == r#"CN"# { 0.13_f64 } else { 0.15_f64 };
    row.height_twips * rate
}
