// The model runs locally. A single WASM thread keeps initialization independent of shared memory.
const ort=window.ort;
export const {env,Tensor}=ort;
export const InferenceSession={
 async create(bytes){
  window.dispatchEvent(new Event('eclipse-init'));
  env.wasm.numThreads=1;
  env.wasm.proxy=false;
  env.wasm.wasmPaths='https://cdn.jsdelivr.net/npm/onnxruntime-web@1.18.0/dist/';
  return ort.InferenceSession.create(bytes,{executionProviders:['wasm'],enableCpuMemArena:false,enableMemPattern:false,graphOptimizationLevel:'basic'});
 }
};
