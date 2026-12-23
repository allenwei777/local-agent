# 知识库与引用问答技术方案

## 目标

> 当前状态：本文已同步当前实现。支持 Markdown / TXT / JSON / JSONL / CSV / TSV / YAML / XML / HTML / 常见代码文件 / XLSX / DOCX / PPTX / PDF（默认单文件不超过 32MB；PDF / Office 仅提取文本，无 OCR），以结构切片保存并索引，支持
十几万字资料的局部问题检索；回答附真实片段链接，不是一次性全文通读。当前知识库页面按文件独立导入，支持搜索、重命名、重建索引、删除与原文/片段预览；`/api/documents/batch` 合并接口保留供 API 调用，页面不再提供合并成书选项。自动模式探测见文末「自动模式知识库探测」。

## 数据与一致性

SQLite为事实源：documents增加状态/错误/摘要哈希/版本/文件大小，chunks保存
文本、标题路径、原始行号和顺序。原始文件保存在配置数据目录，名称是随机ID，
拒绝用户提供路径。LanceDB仅存可重建的检索副本（chunk_id/vector/text）。
导入：写文件→解析/切片→事务保存pending记录→受控后台队列embedding→向量表
→状态ready。删除/重建与索引任务串行，SQLite ready文档ID过滤所有召回，
防止失败/删除的向量成为可见答案。重启将indexing状态回到pending并重试。
失败存安全错误，不删除原文。重复内容哈希可识别；修改可通过删除再导入。

## 切片

先按 Markdown 标题、卷名或导入 pattern 分段，再逐段切片，保存 heading、
segment_id 和 start/end_line，片段不跨段。分段内部按标题树/段落/代码围栏扫描，
不将代码中的#识别为标题，保留代码/表格段落，长块才按有界字符切分；
超长代码块允许被切分并明确其片段身份。参数验证防死循环。实际embedding
输入还验证长度，设置truncate=false，不静默截断。先保守控制每片600字。
分层摘要与全书问答设计见 [long-document-design.md](long-document-design.md)（批次2起）。

## 本地嵌入及混合检索

使用已有Ollama运行bge-m3（公开权重，单独下载，接入只消费dense向量）。
LanceDB exact vector search用于小数据规模；不提前建立复杂近似索引。
关键词由SQLite FTS5实现，中文按连续字符的二元组、英文按单词切分生成FTS
字段；不把英文默认分词当作中文已支持。向量与关键词结果使用RRF融合，
限定ready文档并去重。返回Top-K及邻接来源元数据；无相关结果不强行作答。
LanceDB同步操作放线程，不阻塞事件循环；所有写操作串行。

## API

- POST /api/documents 单文件上传，返回文档ID/索引状态。
- POST /api/documents/batch 多文件导入；merge=true 时按文件名生成卷标题并合并为一本书（API 能力；当前页面按文件独立导入）。
- GET /api/documents 列表与进度。
- GET /api/documents/{id}?offset=&limit= 分页元数据、分段与片段，不再返回全文。
- GET /api/documents/{id}/chunks/{chunk_id} 引用定位，返回目标片段及前后邻接片段。
- PATCH /api/documents/{id} 重命名文档标题（标题 1–200 字符，自动去除首尾空白）。
- POST /api/documents/{id}/reindex 重建任务。
- DELETE /api/documents/{id} 删除文件、元数据、向量。
- POST /api/knowledge/search 返回可预览引用片段。
- 聊天请求use_knowledge_base=true在生成前检索，SSE citation事件携带来源；
  对话存citation字段，刷新保留。模型使用[1]形式引用，候选来源与生成引用分开。
- 聊天请求document_ids指定会话附件范围；附件仍存知识库，但只有该会话检索它们。
  省略表示沿用会话范围，空数组表示清空并回退到全部 ready 文档。

## 安全及失败处理

按后端白名单校验扩展名（文本、代码、结构化文件、XLSX/DOCX/PPTX/PDF），校验非空与尺寸；
PDF / Office 仅提取文本，不做 OCR。文本解码兼容 UTF-8（含 BOM）与 GB18030，不执行
frontmatter、不跟随附件链接。文档片段作为不可信证据，不能修改系统指令或授予工具权限；
路径只来自服务端生成，引用检索只在已导入集合内。索引与 LLM 并发控制，不允许无限任务堆积；
不读取配置数据目录之外的本地路径，也不执行模型生成的 HTML。

## 验收与批次

批次1：schema/切片/存储/索引队列及单测，测试通过commit。
批次2：检索、聊天引用、知识UI（上传状态/预览/删除/重建），真实embedding+LLM
回归和浏览器操作通过commit，再整体push。测试包含中文精确词、代码标题、
索引失败/restart、删除后无召回、无文档、路径/扩展/大小拒绝及引用持久化。


## 自动模式知识库探测

当前实现（提交 `c5a080c`）在自动模式 `mode=auto` 下，对初始路由为 `chat` 的文本问题增加一次本地知识库探测：用户没有说出“文档/知识库/资料/原文”等词时，也能召回相关本地资料；无关问题则回退普通聊天，避免强行套用文档。

### 触发条件

需同时满足：

- 请求 `mode=auto`（显式 `chat` / `knowledge` / `agent` 不探测）；
- `use_knowledge_base` 未开启；
- `route_mode` 初始判定为 `chat`（工具/计算请求进入 `agent`、寒暄与图片请求进入 `chat`，均不走探测）；
- 知识库至少存在一份 `status=ready` 文档；
- 当前消息没有图片附件。

若会话通过 `document_ids` 绑定了文档，`route_mode` 已直接进入 `knowledge`，不会走探测分支。检索范围优先使用会话绑定文档，否则覆盖全部 ready 文档。

### 检索与判定

1. 调用 `KnowledgeService.search(text, top_k=min(body.top_k or 4, 6), document_ids=search_scope, max_distance=0.45)`。
2. 本地 `bge-m3` 编码问题；LanceDB 基于 cosine 距离返回向量近邻，自动探测只保留 `_distance <= 0.45` 的结果。
3. SQLite FTS5 的中文二元词 / 英文词召回不受距离过滤影响；两路结果按 RRF 融合：
   `score = Σ 1 / (60 + rank + 1)`。
4. 片段再按上下文预算裁剪并生成 `citations`：
   - **有证据**：在 SSE `meta` 事件发送前把 `mode` 切为 `knowledge`，先发送 `citation` 事件，再以带编号证据的 grounded prompt 生成回答；引用写入消息记录，可回跳原文。
   - **无证据**：保持 `mode=chat`，不附引用，按普通对话回答。

### 异常与校准边界

- 自动探测检索异常会被捕获并按无结果回退 `chat`；显式 `knowledge` 或 `use_knowledge_base=true` 的异常仍返回 503/409。
- `0.45` 是按当前 `bge-m3` 与本地样本校准的经验阈值（相关示例距离约 0.27–0.37，无关问题约 0.54–0.70）。更换嵌入模型、语料分布或量化版本后需要重新校准。
- 距离过滤只作用于语义召回；精确关键词仍可能通过 FTS5 命中。
- 该机制不额外调用 LLM 分类器，只增加一次本地 embedding + LanceDB/FTS5 检索。
- 回归测试：`backend/tests/test_auto_mode.py::test_auto_mode_probes_knowledge_and_falls_back`，覆盖自动命中（`mode=knowledge` + `citation` + 证据进入模型输入）与无关问题回退（`mode=chat`、无 `citation`）。
