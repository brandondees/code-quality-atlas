# AACR-Bench fixture slice

A small, hand-picked subset of the AACR-Bench annotations dataset, checked
in so the adapter's and the scorer's tests run offline. Everything larger
stays out: the full dataset is fetched at eval time into a scratch
directory by the `bench-fetch` command, which arrives later in this
stack -- never vendored.

## Source and provenance

- Dataset: <https://huggingface.co/datasets/Alibaba-Aone/aacr-bench>
  (Alibaba Aone team; paper [arXiv 2601.19494](https://arxiv.org/abs/2601.19494)).
- Project: <https://github.com/alibaba/aacr-bench>.
- Pinned dataset revision: `86705ac25e4da6d8fdf178ef12c07bf28de3f491`
  (the dataset repository's state these rows were read at; the scorer's
  report carries the same pin).
- `v1.json` holds rows from the `v1` version, which mixes expert-verified
  correct and incorrect comments; `v2.json` holds rows from the
  positive-only `v2` version. Both files keep the dataset's own field
  names and row shapes verbatim.

## License and attribution

The annotations dataset is published under Apache-2.0. These rows are
redistributed under that license with attribution to the Alibaba Aone
team and the AACR-Bench project, cited above; see the dataset card for
the full terms and the paper for the annotation methodology.

The companion repository snapshots dataset
([Alibaba-Aone/aacr-bench-repos](https://huggingface.co/datasets/Alibaba-Aone/aacr-bench-repos))
is licensed separately ("other": each snapshot abides by the original
repository's own license terms). Its content is therefore **not** checked
in here and must not be: snapshots are fetched at eval time into a scratch
directory, with that license statement kept alongside, and the reviewer
fixtures built from them are cut off before the first review remark
(`bench_key.before_first_remark`), so the graded comments -- the answers --
never reach the reviewed model.

## Selection

Rows were picked by hand to exercise the scorer's and the verify step's
behaviors offline: correct and incorrect labels across a few pull
requests and projects, one left-side span (the scorer's documented skip),
and comments whose text quotes the code they anchor (the quote check's
input). The slice is test material, not a claim about the dataset's
distribution.
