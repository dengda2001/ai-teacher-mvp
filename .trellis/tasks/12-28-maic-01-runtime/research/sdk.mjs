import assert from 'node:assert/strict';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';
import { createHash, randomUUID } from 'node:crypto';
import { resolve } from 'node:path';
const work = resolve(process.env.MAIC_ROOT || '/tmp/maic01') + '/';
const { createRuntimeClient, CONTRACT_VERSION } = await import(work + 'runtime/contract/generated/sdk.ts');

const baseUrl = 'http://127.0.0.1:3091/api';
const sdk = createRuntimeClient({
  baseUrl,
  fetch: (url, init) => fetch(url, {
    ...init, redirect: 'error', signal: AbortSignal.timeout(90000),
    headers: { ...init.headers, origin: new URL(baseUrl).origin },
  }),
});

const manifest = work + 'baseline.json';
const key = () => ({ idempotencyKey: randomUUID() });

async function finish(snapshot) {
  for (let attempt = 0; attempt < 120; attempt++) {
    const result = await snapshot();
    if (result.status === 'succeeded') return result;
    if (['failed', 'cancelled'].includes(result.status)) throw Error(result.errorCode || result.status);
    await sleep(500);
  }
  throw Error('job timeout');
}

async function restore(bytes) {
  const { resource: { id } } = await sdk.registerImport({
    ...key(), body: { name: 'maths.maic.zip', bytes: bytes.length },
  });
  const { upload: { partBytes } } = await sdk.getImportSnapshot({ id });
  assert(partBytes > 0);
  for (let start = 0; start < bytes.length; start += partBytes) {
    await sdk.putImportPart({ id, number: String(1 + start / partBytes), body: bytes.subarray(start, start + partBytes) });
  }
  await sdk.completeImport({ id, ...key() });
  return (await finish(() => sdk.getImportSnapshot({ id }))).courseId;
}

async function inspect(id) {
  const snapshot = await sdk.getCourseSnapshot({ id });
  assert.equal(snapshot.id, id);
  assert(snapshot.owned);
  assert.deepEqual(snapshot.scenes.map(s => s.type), ['slide', 'interactive', 'interactive']);
  const ids = snapshot.scenes.map(s => s.id);
  const { scenes } = await sdk.getCourseScenes({ id, ids: ids.join(',') });
  assert.deepEqual(scenes.map(s => s.id), ids);
  const script = scenes.map(s => s.content.actions.map(a => [a.type, a.text]));
  assert(script[0].some(([type, text]) => type === 'speech' && text));
  const digest = createHash('sha256').update(JSON.stringify(script)).digest('hex');
  console.log('snapshot', id, snapshot.seq, script.map(a => a.length), digest);
  return digest;
}

async function main() {
  const { contractVersion, runtimeVersion, principal } = await sdk.getCapabilities();
  assert.equal(contractVersion, CONTRACT_VERSION);
  assert.equal(principal.ownerId, 'teacher01');
  assert.equal(principal.kind, 'user');
  console.log('contract', contractVersion, runtimeVersion, principal.kind, principal.channel);
  const owned = (await sdk.listCourses()).courses.filter(c => c.owned).map(c => c.id);
  if (process.argv[2] === 'verify') {
    const { ids, digest } = JSON.parse(readFileSync(manifest));
    assert.deepEqual(owned.sort(), [...ids].sort());
    for (const id of ids) assert.equal(await inspect(id), digest);
    return;
  }
  const resume = process.argv[2] === 'resume';
  assert(!existsSync(manifest), 'already completed, use verify');
  assert(resume ? [1, 2].includes(owned.length) : owned.length === 0, 'unexpected course count');
  const id = resume ? process.argv[3] : await restore(
    readFileSync('.trellis/.runtime/openmaic-dual-pilot/maths.maic.zip'),
  );
  if (resume) assert(owned.includes(id), 'resume requires the first imported course ID');
  console.log('imported', id);
  assert.notEqual(id, 'stage-hhTIDzYony6b');
  const digest = await inspect(id);
  await assert.rejects(sdk.copyCourse({ id, ...key(), body: {} }), error => {
    console.log('copyCourse', error.status, error.code);
    return error.code === 'NOT_IMPLEMENTED';
  });
  const path = work + 'roundtrip.maic.zip';
  if (!resume || !existsSync(path)) {
    assert(owned.length < 2);
    const { resource } = await sdk.startExport({ id, ...key(), body: { format: 'course-package' } });
    const job = await finish(() => sdk.getExportSnapshot({ id: resource.id }));
    const bytes = Buffer.from(await (await sdk.getExportContent({ id: job.id })).arrayBuffer());
    assert.equal(bytes.length, job.bytes);
    writeFileSync(work + 'roundtrip.maic.zip', bytes, { flag: 'wx', mode: 0o600 });
    console.log('export', bytes.length);
  }
  const restored = owned.find(other => other !== id) ?? await restore(readFileSync(path));
  assert.notEqual(restored, id);
  assert.equal(await inspect(restored), digest);
  writeFileSync(manifest, JSON.stringify({ ids: [id, restored], digest }), { flag: 'wx', mode: 0o600 });
  try {
    const speech = await sdk.synthesizeSpeech({ body: { text: '课堂测试' } });
    console.log('speech', speech.format, Buffer.from(speech.audio, 'base64').length);
  } catch (error) {
    if (!error.status) throw error;
    console.log('speech', error.status, error.code);
  }
}
main().catch(error => {
  console.error(error.status, error.code, error.message.slice(0, 140), error.stack.split('\n').filter(s => s.includes('sdk.mjs:')));
  process.exitCode = 1;
});
