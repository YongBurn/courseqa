export async function resolve(specifier, context, nextResolve) {
  if (specifier === 'esbuild') {
    return {
      url: new URL('./esbuild-shim.mjs', import.meta.url).href,
      shortCircuit: true,
    }
  }
  return nextResolve(specifier, context)
}
