/**
 * zh-CN base copy for M0.
 *
 * FE-80 (FTL migration) is deferred: this module is the single source of UI strings so
 * that no copy is hard-coded in the DOM layer, and a missing key falls back to the key
 * itself instead of rendering an empty node.
 */

export const ZH_CN = {
  'app.title': 'PaperLoop · 每日论文',
  'app.subtitle': 'M0 演示工作台（假数据，不写任何真实文库）',
  'app.subtitle.live': '每日推荐 · 双语 PDF · 自动入库',
  'app.demoBadge': '演示数据',

  'section.candidates': '今日候选',
  'section.candidates.history': '{date} 的候选',
  'section.candidates.short': '候选',
  'section.detail': '候选详情',
  'section.jobs': '任务状态',
  'section.scenario': '演示场景',
  'section.issueSwitch': '选择日报',

  'issue.empty.title': '今天没有候选',
  'issue.empty.body': '本期日报没有候选条目。可以稍后刷新，或检查来源是否全部失败。',
  'issue.meta': '{date} · {count} 个候选',
  'issue.metaFull': '{date} · {timeZone} · 画像 {profile}@{version}',
  'issue.stale': '本期为旧快照（stale），不代表最新来源。',
  'issue.sourceDegraded': '来源 {name} 降级：{warnings}',
  'issue.sourceFailed': '来源 {name} 失败：{warnings}',
  'issue.warning': '提示：{text}',

  'candidate.title': '标题',
  'candidate.titleZh': '中文标题',
  'candidate.creators': '作者',
  'candidate.creatorsMore': '等 {count} 位作者',
  'candidate.venue': '来源',
  'candidate.publishedAt': '发布日期',
  'candidate.evidence': '证据等级',
  'candidate.score': '评分',
  'candidate.scoreTotal': '总分 {total}（{grade}）',
  'candidate.gateFailed': '未通过主题门槛：{reason}',
  'candidate.why': '为什么推荐',
  'candidate.whyOneLine': '一句话',
  'candidate.whyMethod': '方法',
  'candidate.whyResult': '结果',
  'candidate.whyComment': '备注',
  'candidate.matchedProfile': '命中画像',
  'candidate.tex': 'TeX 源码',
  'candidate.duplicate': '库内查重',
  'candidate.duplicateNone': '未发现重复',
  'candidate.duplicateFound': '可能重复：{status}（置信度 {confidence}）',
  'duplicate.same_doi': 'DOI 相同',
  'duplicate.same_arxiv': 'arXiv 相同',
  'duplicate.same_title': '标题相同',
  'duplicate.fuzzy': '模糊匹配',
  'candidate.actions': '可执行动作',
  'candidate.userState': '当前处置',
  'candidate.cost': '费用预估',
  'candidate.costUnknown': '未知',
  'cost.usd': '约 ${usd}',
  'cost.tokens': '{tokens} tokens',
  'candidate.select.build': '生成双语 PDF 并入库',
  'candidate.select.import': '只入库原文',
  'candidate.select.hint': '提交后由后台生成任务，进度在"任务状态"栏查看。',
  'candidate.select.sent': '已提交，后台正在生成任务，进度见"任务状态"栏。',
  'candidate.select.replayed': '重复提交被幂等拦截，未新建任务。',
  'candidate.select.rejected': '命令被拒绝：{reason}',
  'candidate.select.needAction': '该候选当前没有可执行动作。',

  'evidence.fulltext': '全文',
  'evidence.abstract': '仅摘要',
  'evidence.metadata': '仅元数据',

  'tex.unknown': '未知',
  'tex.probing': '探测中',
  'tex.available': '可用',
  'tex.none': '无 e-print 源码',
  'tex.failed': '探测失败',

  'userState.new': '未处理',
  'userState.ignored': '已忽略',
  'userState.later': '稍后再看',
  'userState.selected': '已选择',
  'userState.imported': '已入库',
  'userState.expired': '已过期',

  'job.empty': '暂无任务。',
  'job.id': '任务 {jobId}',
  'job.kind.build_bilingual': '生成双语 PDF',
  'job.kind.import_original': '只入库原文',
  'job.attempt': '第 {attempt} 次尝试',
  'job.progress': '进度 {percent}%（{done}/{total} {unit}）',
  'job.progressCount': '进度 {percent}%（{done}/{total}）',
  'job.progressPercent': '进度 {percent}%',
  'job.progressUnknown': '进度未知',
  'job.errorTitle': '失败原因',
  'job.failedNotice': '任务失败：{title}（{code}），请在任务状态栏查看原因。',
  'job.errorStage': '出错阶段：{stage}',
  'job.errorRetryable': '可重试',
  'job.errorNotRetryable': '不可重试',
  'job.errorCorrelation': '诊断编号 {correlationId}',
  'job.diagnostics': '诊断信息',
  'job.diagnostics.jobId': '任务 ID',
  'job.diagnostics.candidateId': '候选 ID',
  'job.diagnostics.correlationId': '诊断编号',
  'job.diagnostics.artifacts': '产物',
  'job.diagnostics.qualitySummary': '质量摘要',
  'job.diagnostics.qualityRaw': '质量证据（原始）',
  'job.pendingTitle': '等待写回',
  'job.pending.zotero_not_running': 'Zotero 未运行，恢复后自动写回',
  'job.pending.not_authorized': '尚未授权写库',
  'job.pending.library_locked_409': '文库被锁（409），后台退避',
  'job.pending.version_conflict_412': '本地版本冲突（412），回读后重试',
  'job.pending.server_id_changed': 'Server-ID 变化，旧实例缓存作废',
  'job.pending.other': '其它原因',
  'job.contractViolation': '契约不符：{detail}',
  'job.readState': '阅读状态：{state}',
  'job.openOriginal': '打开原文 PDF',
  'job.openBilingual': '打开双语 PDF',
  'job.openDisabled.missing': '尚未写回文库',
  'job.openDisabled.notReady': '产物尚未就绪（{status}）',
  'job.openDisabled.missingInLibrary': '附件在文库中已缺失，需要重新写回',
  'job.openDisabled.noArtifact': '该任务没有这个角色的产物',
  'job.openResult.ok': '已打开附件 {attachmentId}',
  'job.openResult.failed': '打开失败：{reason}',
  'job.artifact': '{role} · {status} · 附件 {attachmentId}',
  'job.artifactNoAttachment': '{role} · {status} · 未写回',
  'job.quality': '质量证据：{text}',
  'job.advance': '推进 fake 任务一步',
  'job.advanceToEnd': '推进到终态',
  'job.advance.caption': '演示控制（仅假数据）',

  'state.queued': '排队中',
  'state.running': '运行中',
  'state.needs_input': '需要你确认',
  'state.pending_write': '等待写回',
  'state.writing': '写库中',
  'state.ready': '机器产物就绪',
  'state.degraded': '降级完成',
  'state.failed': '失败',
  'state.cancelled': '已取消',

  'stage.selected': '已选择',
  'stage.confirming_paper': '核对论文',
  'stage.scaffolding': '搭建工程',
  'stage.translating_sections': '翻译正文',
  'stage.translating_captions': '翻译图表说明',
  'stage.verifying': '质量校验',
  'stage.pending_write': '等待写回',
  'stage.writing': '写库',
  'stage.ready': '完成',
  'progressUnit.sections': '节',

  'role.original_pdf': '原文 PDF',
  'role.bilingual_pdf': '双语 PDF',
  'role.reading_nav_note': '阅读导航',
  'role.source_project_zip': '源码包',
  'role.delivery_note_md': '交付说明',
  'role.log': '日志',
  'role.qa_image': '质检图',

  'artifactStatus.pending_write': '待写回',
  'artifactStatus.ready': '就绪',
  'artifactStatus.degraded': '降级',
  'artifactStatus.failed': '失败',
  'artifactStatus.stale': '过期',
  'artifactStatus.missing_in_library': '库内缺失',

  'reader.reason.missing_attachment_id': '没有明确的 attachmentId',
  'reader.reason.invalid_attachment_id': 'attachmentId 不是正整数',
  'reader.reason.role_mismatch': '产物角色与按钮不匹配',
  'reader.reason.attachment_not_found': '库内找不到该附件',
  'reader.reason.attachment_deleted': '附件已被删除',
  'reader.reason.not_pdf_attachment': '该附件不是 PDF',
  'reader.reason.attachment_key_mismatch': '附件 key 与产物记录不一致',
  'reader.reason.open_failed': '阅读器打开失败',

  'readState.unread': '未读',
  'readState.opened': '已打开',

  'bridge.fake': 'FakeBridge（内存假 Worker）',
  'bridge.file': 'FileBridge（文件通道）',
  'bridge.status': '通道：{kind}',
  'bridge.contractMismatch': '契约不符，未渲染：{detail}',
  'bridge.unavailable': 'Worker 不可达：{detail}',
  'bridge.refresh': '重新对账快照',
  'bridge.refreshing': '对账中…',
  'bridge.lastUpdated': '最后更新 {time}',
  'bridge.neverUpdated': '尚未对账',
  'bridge.eventGap': '事件出现缺口，已回退为整份快照对账。',
  'bridge.skippedFiles': '跳过 {count} 个不合规文件',

  'health.worker': 'Worker {version}',
  'health.zotero': 'Zotero 可达：{reachable}',
  'health.auth': '授权：{state}',
  'health.serverId': '实例 {serverId}',

  'common.yes': '是',
  'common.no': '否',
  'common.unknown': '未知',
  'common.none': '无',
  'common.close': '关闭',
  'common.dismiss': '知道了',
  'detail.empty': '从左侧选择一个候选查看详情',
  'activity.reading': '阅读队列',
  'activity.reading.toggle': '阅读队列（{count}）',
  'activity.empty': '暂无记录。',
  'activity.issue': '{date} · {count} 个候选',
  'activity.readingItem': '{kind} {id}',
  'targetKind.candidate': '候选',
  'targetKind.job': '任务',
  'targetKind.item': '条目',
  'targetKind.issue': '日报',
  'activity.note': '备注：{note}',
  'job.ratingHelpful': '有帮助',
  'job.ratingNotHelpful': '没帮助',
  'job.ratingGroup': '这个结果是否有帮助',
  'candidate.reading.add': '加入阅读队列',
  'activity.remove': '移出',
  'score.topic': '主题',
  'score.method': '方法',
  'score.source': '来源',
  'score.network': '网络',
  'score.application': '应用',
  'score.archive': '时效',
  'quality.englishIntact': '英文完好',
  'quality.englishIntact.value': '英文完好 {value}',
  'quality.englishMissing': '英文有缺失',
  'quality.count.figures': '图 {count}',
  'quality.count.tables': '表 {count}',
  'quality.count.equations': '公式 {count}',
  'quality.captions': '图表说明 {inserted}/{total}',
  'quality.pages': '页数 {source}→{bilingual}',
  'quality.pages.single': '页数 {pages}',
  'quality.sections': '正文 {sections} 节',
  'quality.sections.translated': '正文 {sections} 节 · 已译 {translated} 段',
  'quality.calls': '调用 {calls} 次',
  'quality.tokens': '{tokens} tokens',
  'quality.built': '构建完成',
  'quality.checkerOk': '校验通过',
  'quality.checkerFailed': '校验未通过',
  'quality.other': '另有 {count} 项',
} as const;

export type StringKey = keyof typeof ZH_CN;

/** Keys requested but missing from the dictionary (surfaced by tests). */
export const missingKeys = new Set<string>();

export function t(key: StringKey | string, params?: Record<string, string | number | null | undefined>): string {
  const template = (ZH_CN as Record<string, string>)[key];
  if (template === undefined) {
    missingKeys.add(key);
    return key;
  }
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (_match, name: string) => {
    const value = params[name];
    if (value === null || value === undefined) return '—';
    return String(value);
  });
}

/**
 * Dynamic key with a raw fallback. Used for free-form contract values (e.g. an
 * error stage that is not in the enum): a value without a dictionary entry is
 * shown as-is instead of being recorded as a missing key.
 */
export function tOrRaw(prefix: string, value: string): string {
  const template = (ZH_CN as Record<string, string>)[`${prefix}${value}`];
  return template === undefined ? value : template;
}
