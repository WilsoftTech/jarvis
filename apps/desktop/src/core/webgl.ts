// Decides whether the real-time core should run. Software renderers would compete with Qwen for CPU.

export type GraphicsSupport = "hardware" | "software" | "none";

const SOFTWARE = /swiftshader|llvmpipe|softpipe|software|basic render|microsoft basic/i;

/** Classifies a WebGL renderer string. Pure, so it is unit-tested. */
export function classifyRenderer(renderer: string | null): GraphicsSupport {
  if (renderer === null) return "none";
  return SOFTWARE.test(renderer) ? "software" : "hardware";
}

let cached: GraphicsSupport | null = null;

export function graphicsSupport(): GraphicsSupport {
  if (cached) return cached;
  let name: string | null = null;
  try {
    const canvas = document.createElement("canvas");
    const gl = (canvas.getContext("webgl2") ?? canvas.getContext("webgl")) as WebGLRenderingContext | null;
    if (gl) {
      const info = gl.getExtension("WEBGL_debug_renderer_info");
      name = String(gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER) ?? "");
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    }
  } catch { name = null; }
  cached = classifyRenderer(name);
  return cached;
}
