/* Browser-local work tracking. No vehicle commands or external side effects. */
(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.TashuWorkflow = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  var sequence = 0;
  var statuses = ['ready', 'running', 'paused', 'completed', 'cancelled'];
  function clone(value) {
    try { return JSON.parse(JSON.stringify(value)); }
    catch (_) { throw new Error('작업 데이터는 JSON으로 저장할 수 있어야 합니다.'); }
  }
  function now() { return new Date().toISOString(); }
  function validate(job) {
    if (!job || statuses.indexOf(job.status) === -1 || !Array.isArray(job.steps) || !job.steps.length || !Array.isArray(job.events)) {
      throw new Error('유효한 작업이 필요합니다.');
    }
    if (!Number.isInteger(job.cursor) || job.cursor < 0 || job.cursor > job.steps.length) {
      throw new Error('작업 진행 위치가 올바르지 않습니다.');
    }
    if ((job.status === 'completed') !== (job.cursor === job.steps.length)) {
      throw new Error('작업 상태와 완료 단계가 일치하지 않습니다.');
    }
    if (job.status === 'ready' && job.cursor !== 0) throw new Error('시작 전 작업은 첫 단계여야 합니다.');
    for (var i = 0; i < job.steps.length; i++) {
      if (!job.steps[i] || job.steps[i].status !== (i < job.cursor ? 'completed' : 'pending')) {
        throw new Error('작업 단계의 순서가 올바르지 않습니다.');
      }
    }
  }
  function requireStatus(job, allowed) {
    validate(job);
    if (allowed.indexOf(job.status) === -1) throw new Error('현재 상태에서는 이 작업을 수행할 수 없습니다.');
  }
  function event(job, type, at, index) {
    var item = {type:type, at:at};
    if (index !== undefined) item.stepIndex = index;
    job.events.push(item);
    job.updatedAt = at;
  }
  function create(plan, meta) {
    if (!plan || !Array.isArray(plan.steps) || !plan.steps.length || plan.steps.some(function (s) { return !s || typeof s !== 'object' || Array.isArray(s); })) {
      throw new Error('하나 이상의 유효한 단계가 있는 작업안이 필요합니다.');
    }
    var copiedPlan = clone(plan), at = now();
    return {
      id:'local-job-' + Date.now() + '-' + (++sequence),
      status:'ready', cursor:0,
      steps:copiedPlan.steps.map(function (s) { return Object.assign({}, clone(s), {status:'pending', completedAt:null}); }),
      events:[], plan:copiedPlan, meta:clone(meta || {}), createdAt:at, updatedAt:at
    };
  }
  function start(job) {
    requireStatus(job, ['ready']);
    var next = clone(job), at = now();
    next.status = 'running'; next.startedAt = at; event(next, 'started', at);
    return next;
  }
  function advance(job) {
    // First click starts a ready job; subsequent clicks complete exactly one step.
    if (job && job.status === 'ready') return start(job);
    requireStatus(job, ['running']);
    var next = clone(job), at = now(), index = next.cursor;
    next.steps[index].status = 'completed'; next.steps[index].completedAt = at;
    next.cursor += 1; event(next, 'step-completed', at, index);
    if (next.cursor === next.steps.length) {
      next.status = 'completed'; next.completedAt = at; event(next, 'completed', at);
    }
    return next;
  }
  function pause(job) {
    requireStatus(job, ['running']);
    var next = clone(job); next.status = 'paused'; event(next, 'paused', now()); return next;
  }
  function resume(job) {
    requireStatus(job, ['paused']);
    var next = clone(job); next.status = 'running'; event(next, 'resumed', now()); return next;
  }
  function cancel(job) {
    requireStatus(job, ['ready', 'running', 'paused']);
    var next = clone(job), at = now(); next.status = 'cancelled'; next.cancelledAt = at;
    event(next, 'cancelled', at); return next;
  }
  return {create:create, start:start, advance:advance, pause:pause, resume:resume, cancel:cancel};
}));
