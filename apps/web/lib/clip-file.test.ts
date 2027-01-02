import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { ApiError } from "@/lib/api";
import { bringClip, leavesByTheSheet } from "@/lib/clip-file";

const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.2 Mobile/15E148 Safari/604.1";
const MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.2 Safari/605.1.15";
const ANDROID = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36";
const canShare = () => true;

test("only an iPhone or an iPad that can share a film opens the sheet", () => {
  assert.equal(leavesByTheSheet({ userAgent: IPHONE, maxTouchPoints: 5, canShare }), true);
  assert.equal(leavesByTheSheet({ userAgent: MAC, maxTouchPoints: 5, canShare }), true, "an iPad says it is a Mac");
  assert.equal(leavesByTheSheet({ userAgent: MAC, maxTouchPoints: 0, canShare }), false);
  assert.equal(leavesByTheSheet({ userAgent: ANDROID, maxTouchPoints: 5, canShare }), false);
  assert.equal(leavesByTheSheet({ userAgent: IPHONE, maxTouchPoints: 5, canShare: () => false }), false);
  assert.equal(leavesByTheSheet({ userAgent: IPHONE, maxTouchPoints: 5 }), false, "a browser inside an app");
});

const URL_ = "https://media.example/media/clips/a.mp4?exp=1&sig=b&dl=clipsfactory-nolwa-01.mp4";
const film = (chunks: number[], status = 200, length = true) =>
  new Response(
    new ReadableStream({
      start(stream) {
        for (const size of chunks) stream.enqueue(new Uint8Array(size).fill(7));
        stream.close();
      },
    }),
    { status, headers: length ? { "content-length": String(chunks.reduce((a, b) => a + b, 0)) } : {} },
  );

afterEach(() => mock.restoreAll());

test("the film comes whole, under the name the server gave it, and says how far it is", async () => {
  mock.method(globalThis, "fetch", async () => film([30, 50, 20]));
  const seen: number[] = [];
  const file = await bringClip(URL_, (percent) => seen.push(percent));
  assert.deepEqual([file.name, file.type, file.size], ["clipsfactory-nolwa-01.mp4", "video/mp4", 100]);
  assert.deepEqual(seen, [30, 80, 100]);
});

test("a film whose size nobody told still comes", async () => {
  mock.method(globalThis, "fetch", async () => film([30, 50], 200, false));
  const seen: number[] = [];
  assert.equal((await bringClip(URL_, (percent) => seen.push(percent))).size, 80);
  assert.deepEqual(seen, []);
});

test("a refused film is an error, never an empty file", async () => {
  mock.method(globalThis, "fetch", async () => film([12], 403));
  await assert.rejects(bringClip(URL_, () => {}), (error) => error instanceof ApiError && error.status === 403);
});

test("a connection that goes silent is told as a connection problem", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  mock.method(
    globalThis,
    "fetch",
    async (_: string, { signal }: RequestInit) =>
      new Response(
        new ReadableStream({
          start(stream) {
            stream.enqueue(new Uint8Array(10));
            signal!.addEventListener("abort", () => stream.error(signal!.reason));
          },
        }),
        { headers: { "content-length": "100" } },
      ),
  );
  const brought = bringClip(URL_, () => {});
  await new Promise(setImmediate);
  t.mock.timers.tick(20_000);
  await assert.rejects(brought, TypeError);
});
