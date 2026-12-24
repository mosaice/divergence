//! `samename@1`：跨 ≥ 2 个文件的同名顶层定义。

use std::collections::{BTreeMap, BTreeSet};

use crate::dataset::Dataset;

use super::{round4, Group, GroupExtra, LayerDiagnostics, LayerSource};

pub const NAME: &str = "samename";
pub const VERSION: u32 = 1;

pub fn run(data: &Dataset, min_files: usize) -> (Vec<Group>, LayerDiagnostics) {
    let mut by_name: BTreeMap<&str, Vec<(usize, u32, u32)>> = BTreeMap::new();
    for entry in &data.samename_entries {
        by_name.entry(entry.name.as_str()).or_default().push((
            entry.file.0 as usize,
            entry.start1,
            entry.end1,
        ));
    }

    let mut groups = Vec::new();
    for (name, items) in by_name {
        let distinct_files: BTreeSet<usize> = items.iter().map(|&(f, _, _)| f).collect();
        if distinct_files.len() < min_files.max(2) {
            continue;
        }
        let mut members: Vec<String> = items
            .into_iter()
            .map(|(fid, s1, e1)| format!("{}:{}-{}:{}", data.files[fid], s1, e1, name))
            .collect();
        members.sort();
        members.dedup();
        let score = round4((2.0 / distinct_files.len() as f64).min(1.0));
        groups.push(Group {
            source: LayerSource {
                name: NAME.to_string(),
                version: VERSION,
            },
            members,
            score,
            evidence: format!("name:{name};files:{}", distinct_files.len()),
            extra: GroupExtra::default(),
        });
    }

    groups.sort_by(|a, b| {
        b.score
            .total_cmp(&a.score)
            .then_with(|| b.members.len().cmp(&a.members.len()))
            .then_with(|| a.members.cmp(&b.members))
    });

    let diag = LayerDiagnostics {
        name: NAME.to_string(),
        version: VERSION,
        units: data.samename_entries.len(),
        groups: groups.len(),
        ..Default::default()
    };
    (groups, diag)
}
