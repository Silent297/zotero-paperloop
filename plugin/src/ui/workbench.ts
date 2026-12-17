/**
 * DOM renderer for the M0 workbench.
 *
 * Framework-free on purpose: the same bundle mounts into a Zotero tab container
 * (a XUL document) and into a standalone window / browser page. All elements are
 * created in the XHTML namespace so they work in both kinds of document.
 */

import cssText from './workbench.css';
import { t, tOrRaw } from '../i18n/zh-CN';
import type { StringKey } from '../i18n/zh-CN';
import { describeCandidate, describeIssue, describeJob } from '../state/views';
import type { CandidateView, JobView, OpenTargetView } from '../state/views';
import { FAKE_SCENARIOS, SCENARIO_IDS } from '../fixtures';
import type { ScenarioId } from '../fixtures';
import type { WorkbenchController } from './controller';
import { sortIssuesByDateDesc } from '../store/workbenchStore';
import type { WorkbenchState } from '../store/workbenchStore';
import type { Candidate } from '../contracts/types';
import type { PdfRole } from '../reader/adapter';

const XHTML_NS = 'http://www.w3.org/1999/xhtml';
const STYLE_ID = 'paperloop-workbench-style';

export interface MountOptions {
  doc: Document;
  container: Element;
  controller: WorkbenchController;
  /** Demo-only controls; disabled for any non-demo host. */
  allowScenarioSwitch?: boolean;
  allowFakeAdvance?: boolean;
  theme?: 'auto' | 'light' | 'dark';
}

export interface MountedWorkbench {
  root: HTMLElement;
  unmount(): void;
}

/** Per-mount UI state that never belongs to the Worker-owned store. */
interface UiState {
  drawerOpen: boolean;
  drawerToggle: HTMLElement | null;
  drawerPanel: HTMLElement | null;
}

/** How long an info notice stays before it dismisses itself; errors wait for a click. */
const NOTICE_TTL_MS = 5000;

type Child = Node | string | null | undefined;

function el(doc: Document, tag: string, attrs: Record<string, string | null> = {}, children: Child[] = []): HTMLElement {
  const node = doc.createElementNS(XHTML_NS, tag) as HTMLElement;
  for (const [name, value] of Object.entries(attrs)) {
    if (value === null) continue;
    node.setAttribute(name, value);
  }
  for (const child of children) {
    if (child === null || child === undefined) continue;
    node.appendChild(typeof child === 'string' ? doc.createTextNode(child) : child);
  }
  return node;
}

function row(doc: Document, labelKey: StringKey, value: Child): HTMLElement {
  return el(doc, 'div', { class: 'pl-row' }, [
    el(doc, 'span', { class: 'pl-label' }, [t(labelKey)]),
    el(doc, 'span', { class: 'pl-value' }, [value]),
  ]);
}

function pill(doc: Document, text: string, tone: 'ok' | 'danger' | 'warn' | 'neutral' = 'neutral'): HTMLElement {
  return el(doc, 'span', { class: 'pl-pill', 'data-tone': tone }, [text]);
}

function stateTone(state: JobView['state']): 'ok' | 'danger' | 'warn' | 'neutral' {
  switch (state) {
    case 'ready':
      return 'ok';
    case 'failed':
      return 'danger';
    case 'pending_write':
    case 'needs_input':
    case 'degraded':
      return 'warn';
    default:
      return 'neutral';
  }
}

/** The candidate in the shown issue first, then newest issue first; null when unknown. */
function findCandidate(state: WorkbenchState, candidateId: string): Candidate | null {
  const byDate = sortIssuesByDateDesc(state.issues);
  const shown = byDate.find((issue) => issue.issueId === state.selectedIssueId);
  const ordered = shown ? [shown, ...byDate.filter((issue) => issue !== shown)] : byDate;
  for (const issue of ordered) {
    const found = issue.candidates.find((candidate) => candidate.candidateId === candidateId);
    if (found) return found;
  }
  return null;
}

/** The score colour carries the grade: A good, B neutral, C caution, D poor. */
function scoreTone(grade: string): 'ok' | 'danger' | 'warn' | 'neutral' {
  switch (grade) {
    case 'A':
      return 'ok';
    case 'C':
      return 'warn';
    case 'D':
      return 'danger';
    default:
      return 'neutral';
  }
}

export function injectStyles(doc: Document): void {
  if (doc.getElementById(STYLE_ID)) return;
  const style = doc.createElementNS(XHTML_NS, 'style') as HTMLStyleElement;
  style.id = STYLE_ID;
  style.textContent = cssText;
  (doc.head ?? doc.documentElement).appendChild(style);
}

function detectDark(doc: Document, theme: MountOptions['theme']): boolean {
  if (theme === 'dark') return true;
  if (theme === 'light') return false;
  const root = doc.documentElement;
  if (root.hasAttribute('dark') || root.classList.contains('dark')) return true;
  const view = doc.defaultView;
  return typeof view?.matchMedia === 'function' ? view.matchMedia('(prefers-color-scheme: dark)').matches : false;
}

function renderHeader(doc: Document, options: MountOptions, state: WorkbenchState, ui: UiState): HTMLElement {
  const controller = options.controller;
  const isFake = state.bridgeKind === 'fake';
  const children: Child[] = [el(doc, 'h1', { class: 'pl-title' }, [t('app.title')])];
  if (isFake) {
    // Demo wording exists only for the fake bridge; a real bridge writes to the library.
    children.push(
      el(doc, 'span', { class: 'pl-badge' }, [t('app.demoBadge')]),
      el(doc, 'p', { class: 'pl-subtitle' }, [t('app.subtitle')]),
    );
  } else {
    children.push(el(doc, 'p', { class: 'pl-subtitle' }, [t('app.subtitle.live')]));
  }

  const toolbar: Child[] = [];
  if (isFake && options.allowScenarioSwitch) {
    const select = el(doc, 'select', { id: 'pl-scenario-select', 'aria-label': t('section.scenario') });
    for (const id of SCENARIO_IDS) {
      const option = el(doc, 'option', { value: id }, [FAKE_SCENARIOS[id].label]);
      if (id === state.scenario) option.setAttribute('selected', 'selected');
      select.appendChild(option);
    }
    select.addEventListener('change', () => {
      controller.setScenario((select as HTMLSelectElement).value as ScenarioId);
    });
    toolbar.push(el(doc, 'label', { class: 'pl-scenario' }, [t('section.scenario'), select]));
  }

  const refresh = el(doc, 'button', { class: 'pl-button', type: 'button' }, [t('bridge.refresh')]);
  refresh.addEventListener('click', () => {
    void controller.refresh();
  });
  toolbar.push(refresh);

  const toggle = el(
    doc,
    'button',
    {
      class: 'pl-button',
      type: 'button',
      id: 'pl-drawer-toggle',
      'aria-controls': 'pl-drawer',
      'aria-expanded': ui.drawerOpen ? 'true' : 'false',
    },
    [t('activity.reading.toggle', { count: state.queues?.reading.length ?? 0 })],
  );
  toggle.addEventListener('click', () => {
    setDrawerOpen(ui, !ui.drawerOpen, false);
    if (ui.drawerOpen) ui.drawerPanel?.querySelector<HTMLElement>('.pl-drawer-close')?.focus();
  });
  toolbar.push(toggle);
  ui.drawerToggle = toggle;

  if (isFake) {
    toolbar.push(el(doc, 'span', { class: 'pl-meta' }, [t('bridge.status', { kind: t('bridge.fake') })]));
  }

  if (state.health) {
    toolbar.push(
      el(doc, 'span', { class: 'pl-meta' }, [
        t('health.worker', { version: state.health.workerVersion }),
        ' · ',
        t('health.zotero', { reachable: t(state.health.zoteroReachable ? 'common.yes' : 'common.no') }),
        ' · ',
        t('health.auth', { state: state.health.authState }),
      ]),
    );
  }

  return el(doc, 'header', { class: 'pl-header' }, [
    ...children,
    el(doc, 'div', { class: 'pl-toolbar' }, toolbar),
  ]);
}

function renderNotice(doc: Document, options: MountOptions, state: WorkbenchState): HTMLElement {
  const notice = state.notice;
  const close = el(
    doc,
    'button',
    { class: 'pl-button pl-button--compact pl-notice-close', type: 'button', 'aria-label': t('common.close') },
    [t('common.close')],
  );
  close.addEventListener('click', () => options.controller.dismissNotice());
  return el(
    doc,
    'div',
    {
      class: 'pl-notice',
      role: 'status',
      'aria-live': 'polite',
      'data-kind': notice?.kind ?? 'info',
      ...(notice ? {} : { hidden: 'hidden' }),
    },
    [el(doc, 'span', { class: 'pl-notice-text' }, [notice ? notice.text : '']), notice ? close : null],
  );
}

function renderCandidateCard(doc: Document, view: CandidateView, selected: boolean, onSelect: () => void): HTMLElement {
  const button = el(
    doc,
    'button',
    {
      class: 'pl-card-button',
      type: 'button',
      'aria-pressed': selected ? 'true' : 'false',
      'data-candidate-id': view.candidateId,
    },
    [
      el(doc, 'span', { class: 'pl-title-text' }, [view.title]),
      el(doc, 'span', { class: 'pl-meta pl-wrap' }, [view.creatorsText]),
      // Two pills only: the score and the evidence level. TeX availability and the
      // default "new" state live in the detail panel; a real disposition is plain text.
      el(doc, 'span', { class: 'pl-row' }, [
        pill(doc, view.scoreTotalText, scoreTone(view.grade)),
        pill(doc, view.evidenceLabel, 'neutral'),
        view.userState === 'new' ? null : el(doc, 'span', { class: 'pl-meta' }, [view.userStateLabel]),
      ]),
    ],
  );
  button.addEventListener('click', onSelect);
  return button;
}

/** One issue at a time; history is reachable through the date switcher. */
function renderCandidates(doc: Document, options: MountOptions, state: WorkbenchState): HTMLElement {
  const issues = sortIssuesByDateDesc(state.issues);
  const current = issues.find((issue) => issue.issueId === state.selectedIssueId) ?? issues[0] ?? null;
  const isNewest = current !== null && current.issueId === issues[0]?.issueId;
  const heading =
    current && !isNewest
      ? t('section.candidates.history', { date: current.localDate })
      : t('section.candidates');
  const panel = el(doc, 'section', { class: 'pl-panel', 'aria-label': t('section.candidates') }, [
    el(doc, 'h2', {}, [heading]),
  ]);

  if (state.status === 'contract_mismatch' || state.status === 'unavailable') {
    panel.appendChild(
      el(doc, 'div', { class: 'pl-error-box' }, [
        t('bridge.contractMismatch', { detail: state.contractDetail ?? t('common.unknown') }),
      ]),
    );
    return panel;
  }

  if (!current) {
    panel.appendChild(
      el(doc, 'div', { class: 'pl-empty' }, [
        el(doc, 'strong', {}, [t('issue.empty.title')]),
        el(doc, 'p', {}, [t('issue.empty.body')]),
      ]),
    );
    return panel;
  }

  if (issues.length > 1) {
    const select = el(doc, 'select', { id: 'pl-issue-select', 'aria-label': t('section.issueSwitch') });
    for (const issue of issues) {
      const option = el(doc, 'option', { value: issue.issueId }, [
        t('activity.issue', { date: issue.localDate, count: issue.candidates.length }),
      ]);
      if (issue.issueId === current.issueId) option.setAttribute('selected', 'selected');
      select.appendChild(option);
    }
    select.addEventListener('change', () => {
      options.controller.selectIssue((select as HTMLSelectElement).value);
    });
    panel.appendChild(el(doc, 'label', { class: 'pl-scenario' }, [t('section.issueSwitch'), select]));
  }

  const view = describeIssue(current);
  panel.appendChild(el(doc, 'p', { class: 'pl-meta pl-wrap', title: view.metaFullText }, [view.metaText]));
  if (view.isStale) {
    panel.appendChild(el(doc, 'div', { class: 'pl-warn-box' }, [t('issue.stale')]));
  }
  for (const source of view.degradedSources) {
    panel.appendChild(
      el(doc, 'div', { class: 'pl-warn-box' }, [
        t(source.status === 'failed' ? 'issue.sourceFailed' : 'issue.sourceDegraded', {
          name: source.name,
          warnings: source.warnings.join('；') || t('common.none'),
        }),
      ]),
    );
  }
  for (const warning of view.warnings) {
    panel.appendChild(el(doc, 'p', { class: 'pl-meta pl-wrap' }, [t('issue.warning', { text: warning })]));
  }

  if (current.candidates.length === 0) {
    panel.appendChild(
      el(doc, 'div', { class: 'pl-empty' }, [
        el(doc, 'strong', {}, [t('issue.empty.title')]),
        el(doc, 'p', {}, [t('issue.empty.body')]),
      ]),
    );
    return panel;
  }

  const list = el(doc, 'ul', { class: 'pl-list' });
  for (const candidate of current.candidates) {
    const candidateView = describeCandidate(candidate);
    const item = el(doc, 'li', {}, [
      renderCandidateCard(doc, candidateView, candidateView.candidateId === state.selectedCandidateId, () => {
        options.controller.selectCandidate(candidateView.candidateId);
      }),
    ]);
    list.appendChild(item);
  }
  panel.appendChild(list);

  return panel;
}

function renderDetail(doc: Document, options: MountOptions, state: WorkbenchState): HTMLElement {
  const panel = el(doc, 'section', { class: 'pl-panel', 'aria-label': t('section.detail') }, [
    el(doc, 'h2', {}, [t('section.detail')]),
  ]);

  const candidate = state.selectedCandidateId ? findCandidate(state, state.selectedCandidateId) : null;

  if (!candidate) {
    panel.appendChild(el(doc, 'div', { class: 'pl-empty' }, [t('detail.empty')]));
    return panel;
  }

  const view = describeCandidate(candidate);
  panel.appendChild(el(doc, 'div', { class: 'pl-card' }, [
    el(doc, 'div', { class: 'pl-title-text pl-title-text--full' }, [view.title]),
    view.titleZh ? el(doc, 'div', { class: 'pl-muted pl-wrap' }, [view.titleZh]) : null,
    row(doc, 'candidate.creators', view.creatorsText),
    row(doc, 'candidate.venue', view.venueText),
    row(doc, 'candidate.publishedAt', view.publishedText),
    row(doc, 'candidate.evidence', view.evidenceLabel),
    row(doc, 'candidate.score', view.scoreTotalText),
    row(doc, 'candidate.tex', view.texLabel),
    row(doc, 'candidate.duplicate', view.duplicateText),
    row(doc, 'candidate.userState', view.userStateLabel),
    row(doc, 'candidate.cost', view.costText),
  ]));

  if (view.gateFailedText) {
    panel.appendChild(el(doc, 'div', { class: 'pl-warn-box' }, [view.gateFailedText]));
  }

  const scoreCard = el(doc, 'div', { class: 'pl-card' }, [el(doc, 'strong', {}, [t('candidate.score')])]);
  for (const dimension of view.scoreDimensions) {
    const ratio = dimension.weight > 0 ? Math.max(0, Math.min(1, dimension.score / dimension.weight)) : 0;
    scoreCard.appendChild(
      el(doc, 'div', { class: 'pl-row pl-score-row' }, [
        el(doc, 'span', { class: 'pl-label' }, [t(dimension.labelKey)]),
        el(doc, 'span', { class: 'pl-value' }, [`${dimension.score} / ${dimension.weight}`]),
        el(doc, 'span', { class: 'pl-meter', 'aria-hidden': 'true' }, [
          el(doc, 'span', { style: `width:${Math.round(ratio * 100)}%` }),
        ]),
      ]),
    );
  }
  panel.appendChild(scoreCard);

  const whyCard = el(doc, 'div', { class: 'pl-card' }, [
    el(doc, 'strong', {}, [t('candidate.why')]),
    row(doc, 'candidate.whyOneLine', view.why.oneLine),
    row(doc, 'candidate.whyMethod', view.why.method),
    row(doc, 'candidate.whyResult', view.why.result),
    row(doc, 'candidate.whyComment', view.why.comment),
    row(doc, 'candidate.matchedProfile', view.matchedProfile.join('、') || t('common.none')),
  ]);
  panel.appendChild(whyCard);

  const actions = el(doc, 'div', { class: 'pl-actions' });
  const pending = state.pendingCommands.length > 0;
  if (view.actions.includes('build_bilingual')) {
    const button = el(
      doc,
      'button',
      { class: 'pl-button', type: 'button', 'data-variant': 'primary', ...(pending ? { disabled: 'disabled' } : {}) },
      [t('candidate.select.build')],
    );
    button.addEventListener('click', () => {
      void options.controller.select(view.candidateId, 'build_bilingual');
    });
    actions.appendChild(button);
  }
  if (view.actions.includes('import_original')) {
    const button = el(
      doc,
      'button',
      { class: 'pl-button', type: 'button', ...(pending ? { disabled: 'disabled' } : {}) },
      [t('candidate.select.import')],
    );
    button.addEventListener('click', () => {
      void options.controller.select(view.candidateId, 'import_original');
    });
    actions.appendChild(button);
  }
  const readingButton = el(
    doc,
    'button',
    { class: 'pl-button', type: 'button', ...(pending ? { disabled: 'disabled' } : {}) },
    [t('candidate.reading.add')],
  );
  readingButton.addEventListener('click', () => {
    void options.controller.enqueueReading('candidate', view.candidateId, null);
  });
  actions.appendChild(readingButton);
  if (actions.childNodes.length === 0) {
    actions.appendChild(el(doc, 'span', { class: 'pl-muted' }, [t('candidate.select.needAction')]));
  }
  panel.appendChild(actions);
  panel.appendChild(el(doc, 'p', { class: 'pl-meta' }, [t('candidate.select.hint')]));

  return panel;
}

function disabledReasonText(target: OpenTargetView): string {
  switch (target.disabledReason) {
    case 'noArtifact':
      return t('job.openDisabled.noArtifact');
    case 'missingInLibrary':
      return t('job.openDisabled.missingInLibrary');
    case 'notReady':
      return t('job.openDisabled.notReady', {
        status: target.disabledStatus ? tOrRaw('artifactStatus.', target.disabledStatus) : t('common.unknown'),
      });
    default:
      return t('job.openDisabled.missing');
  }
}

function renderOpenButton(
  doc: Document,
  options: MountOptions,
  jobId: string,
  target: OpenTargetView,
): HTMLElement {
  const button = el(
    doc,
    'button',
    {
      class: 'pl-button',
      type: 'button',
      'data-role': target.role,
      'data-attachment-id': target.attachmentId === null ? null : String(target.attachmentId),
      ...(target.enabled ? {} : { disabled: 'disabled', title: disabledReasonText(target) }),
    },
    [t(target.labelKey)],
  );
  button.addEventListener('click', () => {
    void options.controller.openPdf(jobId, target.role as PdfRole);
  });
  // The reason sits under the button so a disabled pair keeps the same geometry.
  return el(doc, 'div', { class: 'pl-open' }, [
    button,
    target.enabled ? null : el(doc, 'span', { class: 'pl-meta pl-wrap' }, [disabledReasonText(target)]),
  ]);
}

/** Explicit 1/5 rating; the pressed state is the local echo of what was submitted. */
function renderRating(doc: Document, options: MountOptions, state: WorkbenchState, jobId: string): HTMLElement {
  const current = state.ratings[jobId] ?? null;
  const button = (labelKey: StringKey, value: 1 | 5): HTMLElement => {
    const node = el(
      doc,
      'button',
      {
        class: 'pl-button pl-button--compact',
        type: 'button',
        'aria-pressed': current === value ? 'true' : 'false',
        title: t(labelKey),
      },
      [t(labelKey)],
    );
    node.addEventListener('click', () => {
      void options.controller.rateJob(jobId, value);
    });
    return node;
  };
  return el(doc, 'div', { class: 'pl-rating', role: 'group', 'aria-label': t('job.ratingGroup') }, [
    button('job.ratingHelpful', 5),
    button('job.ratingNotHelpful', 1),
  ]);
}

/** Everything a reader never needs by default: ids, attachment numbers, raw evidence. */
function renderJobDiagnostics(doc: Document, view: JobView): HTMLElement {
  const body: Child[] = [
    row(doc, 'job.diagnostics.jobId', view.jobId),
    row(doc, 'job.diagnostics.candidateId', view.candidateId),
    row(doc, 'job.diagnostics.correlationId', view.errorCorrelationId ?? t('common.none')),
  ];
  if (view.artifacts.length > 0) {
    const list = el(doc, 'ul', { class: 'pl-list' });
    for (const artifact of view.artifacts) {
      list.appendChild(
        el(doc, 'li', { class: 'pl-wrap' }, [
          artifact.text,
          artifact.qualitySummary
            ? el(doc, 'div', { class: 'pl-meta pl-wrap' }, [
                `${t('job.diagnostics.qualitySummary')}：${artifact.qualitySummary}`,
              ])
            : null,
          artifact.qualityText
            ? el(doc, 'div', { class: 'pl-raw' }, [`${t('job.diagnostics.qualityRaw')}：${artifact.qualityText}`])
            : null,
        ]),
      );
    }
    body.push(el(doc, 'div', { class: 'pl-meta' }, [t('job.diagnostics.artifacts')]), list);
  }
  return el(doc, 'details', { class: 'pl-details' }, [
    el(doc, 'summary', {}, [t('job.diagnostics')]),
    el(doc, 'div', { class: 'pl-details-body' }, body),
  ]);
}

/**
 * Default view: paper title, state, progress, the two open buttons.
 * Everything else (attempt, artifacts, ids, raw evidence) is one disclosure away.
 */
function renderJobCard(doc: Document, options: MountOptions, state: WorkbenchState, view: JobView): HTMLElement {
  const card = el(doc, 'div', { class: 'pl-card pl-job', 'data-job-id': view.jobId });
  const title = findCandidate(state, view.candidateId)?.title ?? view.candidateId;
  card.appendChild(
    el(doc, 'div', { class: 'pl-job-head' }, [
      el(doc, 'div', { class: 'pl-title-text pl-wrap', title }, [title]),
      renderRating(doc, options, state, view.jobId),
    ]),
  );

  const opened = state.openedKeys.some((key) => key.startsWith(`${view.jobId}:`));
  card.appendChild(
    el(doc, 'div', { class: 'pl-row pl-job-status' }, [
      pill(doc, view.stateLabel, stateTone(view.state)),
      view.isActive && view.stageLabel !== view.stateLabel
        ? el(doc, 'span', { class: 'pl-meta' }, [view.stageLabel])
        : null,
      el(doc, 'span', { class: 'pl-meta' }, [view.kindLabel]),
      view.attempt > 1 ? el(doc, 'span', { class: 'pl-meta' }, [view.attemptText]) : null,
      el(doc, 'span', { class: 'pl-meta' }, [t(opened ? 'readState.opened' : 'readState.unread')]),
    ]),
  );

  card.appendChild(el(doc, 'div', { class: 'pl-meta pl-wrap' }, [view.progressText]));
  if (view.percent !== null) {
    const bar = el(doc, 'div', {
      class: 'pl-progress',
      role: 'progressbar',
      'aria-valuenow': String(view.percent),
      'aria-valuemin': '0',
      'aria-valuemax': '100',
    });
    bar.appendChild(el(doc, 'span', { style: `width:${view.percent}%` }));
    card.appendChild(bar);
  }

  if (view.contractViolation) {
    card.appendChild(
      el(doc, 'div', { class: 'pl-error-box' }, [
        t('job.contractViolation', { detail: view.contractViolation }),
      ]),
    );
  }

  if (view.errorCode) {
    card.appendChild(
      el(doc, 'div', { class: 'pl-error-box' }, [
        el(doc, 'strong', {}, [`${t('job.errorTitle')}：${view.errorCode}`]),
        el(doc, 'div', {}, [view.errorMessage ?? '']),
        el(doc, 'div', { class: 'pl-meta' }, [
          t('job.errorStage', { stage: view.errorStageLabel ?? t('common.unknown') }),
          ' · ',
          t(view.errorRetryable ? 'job.errorRetryable' : 'job.errorNotRetryable'),
        ]),
      ]),
    );
  }

  if (view.pendingReasonText) {
    card.appendChild(
      el(doc, 'div', { class: 'pl-warn-box' }, [`${t('job.pendingTitle')}：${view.pendingReasonText}`]),
    );
  }

  const actions = el(doc, 'div', { class: 'pl-actions pl-actions--pair' });
  for (const target of [view.openOriginal, view.openBilingual]) {
    // A role this job never produces gets no button at all.
    if (target.disabledReason === 'noArtifact') continue;
    actions.appendChild(renderOpenButton(doc, options, view.jobId, target));
  }
  if (actions.childNodes.length > 0) card.appendChild(actions);

  card.appendChild(renderJobDiagnostics(doc, view));
  return card;
}

/** Reading-queue rows show the paper title; the raw kind/id stays in the tooltip. */
function readingItemLabel(state: WorkbenchState, item: { targetKind: string; targetId: string }): string {
  if (item.targetKind === 'candidate') {
    const candidate = findCandidate(state, item.targetId);
    if (candidate) return candidate.title;
  } else if (item.targetKind === 'job') {
    const job = state.jobs.find((entry) => entry.jobId === item.targetId);
    const candidate = job ? findCandidate(state, job.candidateId) : null;
    if (candidate) return candidate.title;
  } else if (item.targetKind === 'issue') {
    const issue = state.issues.find((entry) => entry.issueId === item.targetId);
    if (issue) return t('activity.issue', { date: issue.localDate, count: issue.candidates.length });
  }
  return t('activity.readingItem', { kind: tOrRaw('targetKind.', item.targetKind), id: item.targetId });
}

/** Open or close the reading-queue drawer; the store is never involved. */
function setDrawerOpen(ui: UiState, open: boolean, focusToggle: boolean): void {
  ui.drawerOpen = open;
  if (ui.drawerPanel) ui.drawerPanel.hidden = !open;
  if (ui.drawerToggle) {
    ui.drawerToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (!open && focusToggle) ui.drawerToggle.focus();
  }
}

/** The reading queue lives in a right-hand overlay drawer, never in the three-column grid. */
function renderDrawer(doc: Document, options: MountOptions, state: WorkbenchState, ui: UiState): HTMLElement {
  const items = state.queues?.reading ?? [];
  const close = el(
    doc,
    'button',
    { class: 'pl-button pl-button--compact pl-drawer-close', type: 'button', 'aria-label': t('common.close') },
    [t('common.close')],
  );
  close.addEventListener('click', () => setDrawerOpen(ui, false, true));

  const body: Child[] = [];
  if (items.length === 0) {
    body.push(el(doc, 'div', { class: 'pl-empty' }, [t('activity.empty')]));
  } else {
    for (const item of items) {
      const remove = el(doc, 'button', { class: 'pl-button pl-button--compact', type: 'button' }, [t('activity.remove')]);
      remove.addEventListener('click', () => {
        void options.controller.dequeueReading(
          item.targetKind as 'candidate' | 'item' | 'job' | 'issue', item.targetId);
      });
      body.push(
        el(doc, 'div', { class: 'pl-row' }, [
          el(doc, 'span', { class: 'pl-value pl-wrap', title: `${item.targetKind} ${item.targetId}` }, [
            readingItemLabel(state, item),
          ]),
          item.note ? el(doc, 'span', { class: 'pl-meta' }, [t('activity.note', { note: item.note })]) : null,
          remove,
        ]),
      );
    }
  }

  const panel = el(
    doc,
    'aside',
    {
      id: 'pl-drawer',
      class: 'pl-drawer',
      'aria-label': t('activity.reading'),
      ...(ui.drawerOpen ? {} : { hidden: 'hidden' }),
    },
    [
      el(doc, 'div', { class: 'pl-drawer-head' }, [
        el(doc, 'h2', {}, [t('activity.reading')]),
        close,
      ]),
      ...body,
    ],
  );
  ui.drawerPanel = panel;
  return panel;
}

function renderJobs(doc: Document, options: MountOptions, state: WorkbenchState): HTMLElement {
  const panel = el(doc, 'section', { class: 'pl-panel', 'aria-label': t('section.jobs') }, [
    el(doc, 'h2', {}, [t('section.jobs')]),
  ]);

  if (state.jobs.length === 0) {
    panel.appendChild(el(doc, 'div', { class: 'pl-empty' }, [t('job.empty')]));
  } else {
    for (const job of state.jobs) {
      panel.appendChild(renderJobCard(doc, options, state, describeJob(job)));
    }
  }

  if (options.allowFakeAdvance && state.bridgeKind === 'fake') {
    panel.appendChild(el(doc, 'div', { class: 'pl-meta' }, [t('job.advance.caption')]));
    const actions = el(doc, 'div', { class: 'pl-actions' }, []);
    const step = el(doc, 'button', { class: 'pl-button', type: 'button' }, [t('job.advance')]);
    step.addEventListener('click', () => options.controller.advanceFake(1));
    const all = el(doc, 'button', { class: 'pl-button', type: 'button' }, [t('job.advanceToEnd')]);
    all.addEventListener('click', () => options.controller.advanceFakeToTerminal());
    actions.appendChild(step);
    actions.appendChild(all);
    panel.appendChild(actions);
  }

  return panel;
}

function render(doc: Document, options: MountOptions, state: WorkbenchState, root: HTMLElement, ui: UiState): void {
  const nodes: Child[] = [
    renderHeader(doc, options, state, ui),
    renderNotice(doc, options, state),
    el(doc, 'main', { class: 'pl-main' }, [
      renderCandidates(doc, options, state),
      renderDetail(doc, options, state),
      renderJobs(doc, options, state),
    ]),
    renderDrawer(doc, options, state, ui),
  ];
  root.replaceChildren(...nodes.filter((node): node is Node => node !== null && node !== undefined));
}

export function mountWorkbench(options: MountOptions): MountedWorkbench {
  const { doc, container, controller } = options;
  injectStyles(doc);

  const root = el(doc, 'div', { class: 'pl-root' });
  if (detectDark(doc, options.theme ?? 'auto')) {
    root.setAttribute('data-pl-theme', 'dark');
  }
  container.appendChild(root);

  const ui: UiState = { drawerOpen: false, drawerToggle: null, drawerPanel: null };
  let noticeTimer: ReturnType<typeof setTimeout> | null = null;
  let lastNotice: WorkbenchState['notice'] = null;

  const onKeyDown = (event: KeyboardEvent): void => {
    if (event.key === 'Escape' && ui.drawerOpen) {
      event.preventDefault();
      setDrawerOpen(ui, false, true);
    }
  };
  root.addEventListener('keydown', onKeyDown);

  const sync = (state: WorkbenchState): void => {
    render(doc, options, state, root, ui);
    if (state.notice !== lastNotice) {
      lastNotice = state.notice;
      if (noticeTimer !== null) clearTimeout(noticeTimer);
      noticeTimer =
        state.notice?.kind === 'info' ? setTimeout(() => controller.dismissNotice(), NOTICE_TTL_MS) : null;
    }
  };

  const unsubscribe = controller.store.subscribe(sync);
  sync(controller.state);

  return {
    root,
    unmount() {
      unsubscribe();
      root.removeEventListener('keydown', onKeyDown);
      if (noticeTimer !== null) clearTimeout(noticeTimer);
      root.remove();
    },
  };
}
