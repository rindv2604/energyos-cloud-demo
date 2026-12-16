import { createOnlineRecognizer, initASRModule } from './voice-asr/index.js';

// VietNote-Zipformer-78M-Streaming by Kaisye, CC BY-NC-SA 4.0.
// https://huggingface.co/Kaisye/VietNote-Zipformer-78M-Streaming
const revision = '8227a1ce93f0412360b6994cdcc8c323a4f5ff19';
const modelRoot = `https://huggingface.co/Kaisye/VietNote-Zipformer-78M-Streaming/resolve/${revision}/streaming/int8/`;
const modelFiles = {
  'encoder.int8.onnx': 71186627,
  'decoder.int8.onnx': 12869829,
  'joiner.int8.onnx': 3202453,
  'tokens.txt': 77730,
};
let recognizer;
let stream;
let session;
let preview = '';
let listened = 0;

function send(type, fields = {}) {
  postMessage({ type, session, ...fields });
}

async function prepare() {
  const runtime = await initASRModule();
  const cache = await self.caches?.open('energyos-voice-model').catch(() => null);
  const files = Object.entries(modelFiles);
  for (const [index, [filename, size]] of files.entries()) {
    const url = modelRoot + filename;
    const cached = await cache?.match(url).catch(() => null);
    if (!cached) send('download', { index: index + 1, total: files.length });
    const response = cached || await fetch(url, { credentials: 'omit' });
    if (!response.ok) throw new Error(`Model HTTP ${response.status}`);
    const bytes = await response.arrayBuffer();
    if (bytes.byteLength !== size) throw new Error(`Invalid model file ${filename}`);
    if (cache && !cached) {
      // Build the stored response from the verified bytes, including after redirects.
      await cache.put(url, new Response(bytes)).catch(() => {});
    }
    runtime.FS_createDataFile('/', filename, new Uint8Array(bytes), true, false, true);
  }
  send('initializing');
  recognizer = createOnlineRecognizer(runtime, {
    modelConfig: {
      transducer: {
        encoder: '/encoder.int8.onnx',
        decoder: '/decoder.int8.onnx',
        joiner: '/joiner.int8.onnx',
      },
      tokens: '/tokens.txt',
      modelType: 'zipformer2',
      numThreads: 1,
      provider: 'cpu',
      debug: 0,
    },
    featConfig: { sampleRate: 16000, featureDim: 80 },
    decodingMethod: 'greedy_search',
    enableEndpoint: 1,
    rule2MinTrailingSilence: 1.2,
  });
}

function decode() {
  while (recognizer.isReady(stream)) recognizer.decode(stream);
  return recognizer.getResult(stream).text.trim();
}

function finish() {
  stream.inputFinished();
  const transcript = decode();
  stream.free();
  stream = null;
  send('final', { transcript });
}

self.onmessage = async ({ data }) => {
  try {
    if (data.type === 'start') {
      session = data.session;
      if (!recognizer) await prepare();
      stream = recognizer.createStream();
      preview = '';
      listened = 0;
      send('ready');
    } else if (data.session !== session) {
      return;
    } else if (data.type === 'stop') {
      stream?.free();
      stream = null;
    } else if (data.type === 'samples' && stream) {
      stream.acceptWaveform(data.rate, data.pcm);
      listened += data.pcm.length / data.rate;
      const text = decode();
      if (text && text !== preview) {
        preview = text;
        send('partial', { text });
      }
      if ((text && recognizer.isEndpoint(stream)) || (!preview && listened >= 10) || listened >= 25) finish();
    }
  } catch (error) {
    console.warn('EnergyOS local speech recognition:', error.message);
    send('error');
  }
};
