(function () {
  'use strict';
  var workflow = typeof TashuWorkflow !== 'undefined' ? TashuWorkflow : require('../frontend/workflow.js');
  var count = 0;
  function assert(ok, label) { if (!ok) throw new Error(label); count++; }
  function rejects(fn, label) { var thrown = false; try { fn(); } catch (_) { thrown = true; } assert(thrown, label); }
  function fixture() { return {steps:[{stationId:'A',type:'start',bikes:0}, {stationId:'B',type:'dropoff',bikes:6}], mapRoute:{geometry:{type:'LineString',coordinates:[[127,36],[127.1,36.1]]}}}; }
  var plan = fixture(), metadata = {assumption:true}, job = workflow.create(plan, metadata);
  assert(job.status === 'ready' && job.cursor === 0 && job.events.length === 0, 'ready defaults');
  plan.steps[0].bikes = 100; metadata.assumption = false;
  assert(job.plan.steps[0].bikes === 0 && job.meta.assumption === true, 'create clones input');
  assert(job.steps !== job.plan.steps && job.steps[0].status === 'pending', 'execution steps isolated from plan');
  var running = workflow.start(job);
  assert(running.status === 'running' && running.cursor === 0 && job.status === 'ready', 'start is immutable');
  assert(running.events[0].type === 'started' && !!running.startedAt, 'start event');
  rejects(function () { workflow.start(running); }, 'duplicate start rejected');
  var advanced = workflow.advance(running);
  assert(advanced.cursor === 1 && advanced.steps[0].status === 'completed' && running.cursor === 0, 'one step only immutable');
  assert(advanced.plan.steps[0].status === undefined, 'plan never marked completed');
  var paused = workflow.pause(advanced);
  assert(paused.status === 'paused' && advanced.status === 'running' && paused.cursor === 1, 'pause immutable');
  rejects(function () { workflow.advance(paused); }, 'cannot advance paused');
  var resumed = workflow.resume(paused);
  assert(resumed.status === 'running' && resumed.cursor === 1, 'resume same step');
  rejects(function () { workflow.resume(resumed); }, 'cannot resume running');
  var completed = workflow.advance(resumed);
  assert(completed.status === 'completed' && completed.cursor === 2 && completed.steps.every(function(s) { return !!s.completedAt; }), 'finish all steps');
  rejects(function () { workflow.advance(completed); }, 'cannot advance terminal');
  rejects(function () { workflow.cancel(completed); }, 'cannot cancel completed');
  var cancelled = workflow.cancel(job);
  assert(cancelled.status === 'cancelled' && job.status === 'ready', 'cancel ready immutable');
  rejects(function () { workflow.start(cancelled); }, 'cannot start cancelled');
  assert(workflow.cancel(paused).status === 'cancelled', 'cancel paused');
  assert(workflow.advance(job).status === 'running' && workflow.advance(job).cursor === 0, 'advance ready only starts');
  rejects(function () { workflow.pause(job); }, 'cannot pause ready');
  rejects(function () { workflow.create({steps:[]}); }, 'empty plan rejected');
  var invalid = JSON.parse(JSON.stringify(running)); invalid.cursor = 1;
  rejects(function () { workflow.advance(invalid); }, 'out of order rejected');
  invalid = JSON.parse(JSON.stringify(running)); invalid.cursor = -1;
  rejects(function () { workflow.advance(invalid); }, 'invalid cursor rejected');
  var second = workflow.create(fixture());
  assert(second.id !== job.id, 'unique local job id');
  var message = 'PASS: ' + count + ' workflow checks';
  if (typeof console !== 'undefined' && console.log) console.log(message); else if (typeof print === 'function') print(message);
}());
