# BADADATAbase Design

[English](#english) | [简体中文](#简体中文)

<a id="english"></a>
## English

### Goal and layout

`scripts/build_bada_database.py` copies existing local BADA data into root-level `BADADATAbase/` without changing source paths or runtime bindings. It never copies pyBADA source code. Git and Python distributions exclude the generated database.

Each dataset lives at `<family>/<version>/<source>/data`, with `metadata.json` beside `data/`:

- `bada3/3.8.1-project-declared/project-runtime`: selected top-level performance and metadata files from `Bada381DataFiles`, plus `BadaAircraftPerformance/SYNONYM.NEW`. The non-recursive copy prevents another version's `BADA.GPF` from entering this set.
- `bada3/3.11/kau-tbosim` and `bada3/3.12/bluesky-performance`: External Data Lake references.
- `bada3/3.16/pybada` and `bada3/3.16-offISA/pybada`: pyBADA references.
- `bada3/unknown/nasa-nats-libbada`: NASA NATS libbada reference.
- `bada4/DUMMY/pybada` and `badah/DUMMY/pybada`: non-production fixtures.

The root also contains `README.md`, `MANIFEST.json`, `CHECKSUMS.sha256`, and `licenses/`. Recursive copies omit version-control files, Python bytecode, and tool caches.

### Version and role evidence

BADA 3.11, 3.12, and 3.16 versions come from each source's `ReleaseSummary`. The 3.16-offISA set has no independent summary, so its evidence is `type=derived-from-bada-3.16-layout` and `evidenceComplete=false`. The adjacent 3.16 summary, layout, and directory name in the pinned pyBADA checkout establish provenance, not an independently verified offISA version.

The project declares the runtime set as BADA 3.8.1, but provides neither a `ReleaseSummary` nor an established version-matched `BADA.GPF`; its evidence is incomplete. `dataRole=runtime-authority` records how the project uses it. `productionReady=false` prevents that label from implying verified version evidence, redistribution rights, or release readiness. NASA stays at `unknown` because its evidence is insufficient. BADA4 and BADAH are DUMMY fixtures. Reference sets do not replace the runtime set.

### License boundary

The manifest identifies pyBADA 0.1.7 at commit `e0abd7216d2872d2bb1f8e88ab0545cede465d09` from `https://github.com/NilsBarner/pybada`. Its `LICENCE.txt` and amendment are copied into `licenses/`; they license pyBADA code, not BADA data.

Public redistribution rights have not been established for every BADA or third-party dataset. Metadata, manifests, and checksums document the mirror but grant no additional rights.

### Failure safety and integrity

The builder constructs and verifies a temporary sibling directory, then replaces the target with directory renames. Any failure removes the temporary build and preserves or restores the previous database. Sources are read-only: the builder does not delete, move, or overwrite them. It rejects an output overlapping the project root or a source. Selection and traversal reject symbolic links instead of following them.

For a dataset digest, files are sorted by relative POSIX path. SHA-256 receives each UTF-8 path, NUL, lowercase content SHA-256, and LF. Dataset metadata and the manifest record file count, byte count, and digest; the manifest aggregates all datasets. Stably sorted `CHECKSUMS.sha256` covers every database file except itself.

Acceptance tests cover eight mappings, restricted 3.8.1 selection, generated-file exclusion, symbolic-link rejection, evidence and role fields, digest and manifest consistency, checksum coverage, `--verify-only`, tamper detection, and dangerous outputs. Tests use minimal fixtures rather than the complete database. The design contains no unresolved placeholders or implied license grants.

<a id="简体中文"></a>
## 简体中文

### 目标与目录

`scripts/build_bada_database.py` 将仓库已有的本地 BADA 数据复制到根目录 `BADADATAbase/`，不改变源路径和运行时绑定，也不复制 pyBADA 源码。生成的数据库不进入 Git 或 Python 发行包。

每个数据集位于 `<family>/<version>/<source>/data`，`metadata.json` 与 `data/` 同级：

- `bada3/3.8.1-project-declared/project-runtime`：从 `Bada381DataFiles` 选择顶层性能及元数据文件，并加入 `BadaAircraftPerformance/SYNONYM.NEW`。非递归复制可阻止其他版本的 `BADA.GPF` 混入。
- `bada3/3.11/kau-tbosim`、`bada3/3.12/bluesky-performance`：External Data Lake 参考数据。
- `bada3/3.16/pybada`、`bada3/3.16-offISA/pybada`：pyBADA 参考数据。
- `bada3/unknown/nasa-nats-libbada`：NASA NATS libbada 参考数据。
- `bada4/DUMMY/pybada`、`badah/DUMMY/pybada`：非生产测试数据。

根目录另有 `README.md`、`MANIFEST.json`、`CHECKSUMS.sha256` 和 `licenses/`。递归复制会排除版本控制文件、Python 字节码和工具缓存。

### 版本与角色证据

BADA 3.11、3.12、3.16 的版本依据各来源的 `ReleaseSummary`。3.16-offISA 没有独立摘要，因此记录 `type=derived-from-bada-3.16-layout` 和 `evidenceComplete=false`。固定 pyBADA 版本中的相邻 3.16 摘要、目录布局和名称只能说明来源，不能独立验证 offISA 版本。

项目将运行数据声明为 BADA 3.8.1，但没有 `ReleaseSummary`，也没有已确认与版本匹配的 `BADA.GPF`，所以证据不完整。`dataRole=runtime-authority` 只记录项目用途；`productionReady=false` 明确该用途不等于版本已验证、拥有再分发权或可发布。NASA 因证据不足保持 `unknown`。BADA4 和 BADAH 是 DUMMY 测试数据。参考数据不替代运行数据。

### 许可边界

清单记录 pyBADA 0.1.7、提交 `e0abd7216d2872d2bb1f8e88ab0545cede465d09` 和上游地址 `https://github.com/NilsBarner/pybada`。构建器将其 `LICENCE.txt` 和补充条款复制到 `licenses/`；这些文件许可 pyBADA 代码，不许可 BADA 数据。

项目尚未确认每个 BADA 或第三方数据集的公开再分发权。元数据、清单和校验和只记录镜像，不扩大授权。

### 故障安全与完整性

构建器在输出目录旁创建临时目录，完成构建和校验后再用目录重命名替换目标。失败时删除临时目录，并保留或恢复旧数据库。源目录只读；构建器不会删除、移动或覆盖源数据。输出与项目根目录或源路径重叠时拒绝执行。选择或遍历遇到符号链接时直接失败，不跟随链接。

计算数据集摘要时，文件按相对 POSIX 路径排序。每个文件依次向 SHA-256 输入 UTF-8 路径、NUL、文件内容 SHA-256 的小写十六进制值和 LF。数据集元数据和总清单记录文件数、字节数及摘要，总清单还汇总全部数据集。稳定排序的 `CHECKSUMS.sha256` 覆盖除自身外的每个数据库文件。

验收测试覆盖八个映射、3.8.1 选择范围、生成文件排除、符号链接拒绝、证据与角色字段、摘要与清单一致性、校验和覆盖、`--verify-only`、篡改检测和危险输出。测试使用最小测试数据，不构建完整数据库。设计中不保留未决占位符，也不暗示额外许可。
