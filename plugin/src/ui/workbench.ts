/**
 * DOM renderer for the M0 workbench.
 *
 * Framework-free on purpose: the same bundle mounts into a Zotero tab container
 * (a XUL document) and into a standalone window / browser page. All elements are
 * created in the XHTML namespace so they work in both kinds of document.
 */

import cssText from './workbench.css';
import { t } from '../i18n/zh-CN';
import type { StringKey } from '../i18n/zh-CN';
import { describeCandidate, describeIssue, describeJob } from '../state/views';
import type { CandidateView, JobView, OpenTargetView } from '../state/views';
import { FAKE_SCENARIOS, SCENARIO_IDS } from '../fixtures';
import type { ScenarioId } from '../fixtures';
import type { WorkbenchController } from './controller';
import type { WorkbenchState } from '../store/workbenchStore';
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

function renderHeader(doc: Document, options: MountOptions, state: WorkbenchState): HTMLElement {
  const controller = options.controller;
  const children: Child[] = [
    el(doc, 'h1', { class: 'pl-title' }, [t('app.title')]),
    el(doc, 'span', { class: 'pl-badge' }, [t('app.demoBadge')]),
    el(doc, 'p', { class: 'pl-subtitle' }, [t('app.subtitle')]),
  ];

  const toolbar: Child[] = [];
  if (options.allowScenarioSwitch) {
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

  toolbar.push(
    el(doc, 'span', { class: 'pl-meta' }, [
      t('bridge.status', { kind: t(state.bridgeKind === 'fake' ? 'bridge.fake' : 'bridge.file') }),
    ]),
  );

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

function renderNotice(doc: Document, state: WorkbenchState): HTMLElement {
  const notice = state.notice;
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
    [notice ? notice.text : ''],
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
      el(doc, 'span', { class: 'pl-row' }, [
        pill(doc, view.scoreTotalText, 'ok'),
        pill(doc, view.evidenceLabel, 'neutral'),
        pill(doc, view.texLabel, view.texLabel === t('tex.unknown') ? 'warn' : 'neutral'),
        pill(doc, view.userStateLabel, 'neutral'),
      ]),
    ],
  );
  button.addEventListener('click', onSelect);
  return button;
}

function renderCandidates(doc: Document, options: MountOptions, state: WorkbenchState): HTMLElement {
  const panel = el(doc, 'section', { class: 'pl-panel', 'aria-label': t('section.candidates') }, [
    el(doc, 'h2', {}, [t('section.candidates')]),
  ]);

  if (state.status === 'contract_mismatch' || state.status === 'unavailable') {
    panel.appendChild(
      el(doc, 'div', { class: 'pl-error-box' }, [
        t('bridge.contractMismatch', { detail: state.contractDetail ?? t('common.unknown') }),
      ]),
    );
    return panel;
  }

  if (state.issues.length === 0) {
    panel.appendChild(el(doc, 'div', { class: 'pl-empty' }, [t('job.empty')]));
    return panel;
  }

  for (const issue of state.issues) {
    const view = describeIssue(issue);
    panel.appendChild(el(doc, 'p', { class: 'pl-meta pl-wrap' }, [view.metaText]));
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

    if (issue.candidates.length === 0) {
      panel.appendChild(
        el(doc, 'div', { class: 'pl-empty' }, [
          el(doc, 'strong', {}, [t('issue.empty.title')]),
          el(doc, 'p', {}, [t('issue.empty.body')]),
        ]),
      );
      continue;
    }

    const list = el(doc, 'ul', { class: 'pl-list' });
    for (const candidate of issue.candidates) {
      const view2 = describeCandidate(candidate);
      const item = el(doc, 'li', {}, [
        renderCandidateCard(doc, view2, view2.candidateId === state.selectedCandidateId, () => {
          options.controller.selectCandidate(view2.candidateId);
        }),
      ]);
      list.appendChild(item);
    }
    panel.appendChild(list);
  }

  return panel;
}

function renderDetail(doc: Document, options: MountOptions, state: WorkbenchState): HTMLElement {
  const panel = el(doc, 'section', { class: 'pl-panel', 'aria-label': t('section.detail') }, [
    el(doc, 'h2', {}, [t('section.detail')]),
  ]);

  const candidate = state.issues
    .flatMap((issue) => issue.candidates)
    .find((entry) => entry.candidateId === state.selectedCandidateId);

  if (!candidate) {
    panel.appendChild(el(doc, 'div', { class: 'pl-empty' }, [t('issue.empty.title')]));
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
    scoreCard.appendChild(
      el(doc, 'div', { class: 'pl-row' }, [
        el(doc, 'span', { class: 'pl-label' }, [dimension.key]),
        el(doc, 'span', { class: 'pl-value' }, [`${dimension.score} / ${dimension.weight}`]),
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
      return t('job.openDisabled.notReady', { status: target.disabledStatus ?? t('common.unknown') });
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
  const wrapper = el(doc, 'div', { class: 'pl-row' }, [button]);
  if (!target.enabled) {
    wrapper.appendChild(el(doc, 'span', { class: 'pl-meta pl-wrap' }, [disabledReasonText(target)]));
  }
  return wrapper;
}

function renderJobCard(doc: Document, options: MountOptions, state: WorkbenchState, view: JobView): HTMLElement {
  const card = el(doc, 'div', { class: 'pl-card', 'data-job-id': view.jobId });
  card.appendChild(
    el(doc, 'div', { class: 'pl-row' }, [
      el(doc, 'strong', { class: 'pl-wrap' }, [t('job.id', { jobId: view.jobId })]),
      pill(doc, view.stateLabel, stateTone(view.state)),
      pill(doc, view.stageLabel, 'neutral'),
      pill(doc, view.kindLabel, 'neutral'),
    ]),
  );
  card.appendChild(el(doc, 'div', { class: 'pl-meta' }, [view.attemptText]));

  if (view.contractViolation) {
    card.appendChild(
      el(doc, 'div', { class: 'pl-error-box' }, [
        t('job.contractViolation', { detail: view.contractViolation }),
      ]),
    );
  }

  card.appendChild(el(doc, 'div', { class: 'pl-meta pl-wrap' }, [view.progressText]));
  if (view.percent !== null) {
    const bar = el(doc, 'div', { class: 'pl-progress', role: 'progressbar', 'aria-valuenow': String(view.percent) });
    const fill = el(doc, 'span', { style: `width:${view.percent}%` });
    bar.appendChild(fill);
    card.appendChild(bar);
  }

  if (view.errorCode) {
    card.appendChild(
      el(doc, 'div', { class: 'pl-error-box' }, [
        el(doc, 'strong', {}, [`${t('job.errorTitle')}：${view.errorCode}`]),
        el(doc, 'div', {}, [view.errorMessage ?? '']),
        el(doc, 'div', { class: 'pl-meta' }, [
          t('job.errorStage', { stage: view.errorStage ?? t('common.unknown') }),
          ' · ',
          t(view.errorRetryable ? 'job.errorRetryable' : 'job.errorNotRetryable'),
          ' · ',
          t('job.errorCorrelation', { correlationId: view.errorCorrelationId ?? t('common.unknown') }),
        ]),
      ]),
    );
  }

  if (view.pendingReasonText) {
    card.appendChild(
      el(doc, 'div', { class: 'pl-warn-box' }, [`${t('job.pendingTitle')}：${view.pendingReasonText}`]),
    );
  }

  if (view.artifacts.length > 0) {
    const list = el(doc, 'ul', { class: 'pl-list' });
    for (const artifact of view.artifacts) {
      list.appendChild(
        el(doc, 'li', { class: 'pl-wrap' }, [
          artifact.text,
          artifact.qualityText ? el(doc, 'div', { class: 'pl-meta pl-wrap' }, [t('job.quality', { text: artifact.qualityText })]) : null,
        ]),
      );
    }
    card.appendChild(list);
  }

  const openedOriginal = state.openedKeys.some((key) => key.startsWith(`${view.jobId}:original_pdf:`));
  const openedBilingual = state.openedKeys.some((key) => key.startsWith(`${view.jobId}:bilingual_pdf:`));
  card.appendChild(
    el(doc, 'div', { class: 'pl-actions' }, [
      renderOpenButton(doc, options, view.jobId, view.openOriginal),
      renderOpenButton(doc, options, view.jobId, view.openBilingual),
    ]),
  );
  const rating = (labelKey: StringKey, value: 1 | 5): HTMLElement => {
    const button = el(doc, 'button', { class: 'pl-button', type: 'button' }, [t(labelKey)]);
    button.addEventListener('click', () => {
      void options.controller.rateJob(view.jobId, value);
    });
    return button;
  };
  card.appendChild(
    el(doc, 'div', { class: 'pl-actions' }, [
      rating('job.ratingHelpful', 5),
      rating('job.ratingNotHelpful', 1),
    ]),
  );
  card.appendChild(
    el(doc, 'div', { class: 'pl-meta' }, [
      t('job.readState', {
        state: t(openedOriginal || openedBilingual ? 'readState.opened' : 'readState.unread'),
      }),
    ]),
  );

  return card;
}

function renderActivity(doc: Document, options: MountOptions, state: WorkbenchState): HTMLElement {
  const panel = el(doc, 'section', { class: 'pl-panel', 'aria-label': t('section.activity') }, [
    el(doc, 'h2', {}, [t('section.activity')]),
  ]);

  const history = el(doc, 'div', { class: 'pl-subsection' }, [el(doc, 'strong', {}, [t('activity.history')])]);
  const issues = [...state.issues].sort((left, right) => right.localDate.localeCompare(left.localDate));
  if (issues.length === 0) {
    history.appendChild(el(doc, 'div', { class: 'pl-empty' }, [t('activity.empty')]));
  } else {
    for (const issue of issues.slice(0, 12)) {
      history.appendChild(
        el(doc, 'div', { class: 'pl-row' }, [
          el(doc, 'span', { class: 'pl-value' }, [
            t('activity.issue', { date: issue.localDate, count: issue.candidates.length }),
          ]),
          issue.isStale ? pill(doc, t('activity.stale'), 'warn') : null,
        ]),
      );
    }
  }
  panel.appendChild(history);

  const reading = el(doc, 'div', { class: 'pl-subsection' }, [el(doc, 'strong', {}, [t('activity.reading')])]);
  const items = state.queues?.reading ?? [];
  if (items.length === 0) {
    reading.appendChild(el(doc, 'div', { class: 'pl-empty' }, [t('activity.empty')]));
  } else {
    for (const item of items) {
      const remove = el(doc, 'button', { class: 'pl-button', type: 'button' }, [t('activity.remove')]);
      remove.addEventListener('click', () => {
        void options.controller.dequeueReading(
          item.targetKind as 'candidate' | 'item' | 'job' | 'issue', item.targetId);
      });
      reading.appendChild(
        el(doc, 'div', { class: 'pl-row' }, [
          el(doc, 'span', { class: 'pl-value' }, [
            t('activity.readingItem', { kind: item.targetKind, id: item.targetId }),
          ]),
          item.note ? el(doc, 'span', { class: 'pl-meta' }, [t('activity.note', { note: item.note })]) : null,
          remove,
        ]),
      );
    }
  }
  panel.appendChild(reading);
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

function render(doc: Document, options: MountOptions, state: WorkbenchState, root: HTMLElement): void {
  const nodes: Child[] = [
    renderHeader(doc, options, state),
    renderNotice(doc, state),
    el(doc, 'main', { class: 'pl-main' }, [
      renderCandidates(doc, options, state),
      renderDetail(doc, options, state),
      renderJobs(doc, options, state),
      renderActivity(doc, options, state),
    ]),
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

  const unsubscribe = controller.store.subscribe((state) => {
    render(doc, options, state, root);
  });
  render(doc, options, controller.state, root);

  return {
    root,
    unmount() {
      unsubscribe();
      root.remove();
    },
  };
}
