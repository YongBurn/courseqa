import childProcess from 'node:child_process'
import { register, syncBuiltinESMExports } from 'node:module'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// DSH Windows sandbox 不允许带管道的子进程。Vite 在 Windows 上会执行一次
// `net use` 探测网络驱动器；这里把它替换为空操作（本机使用本地磁盘，无需映射）。
childProcess.exec = function patchedExec(_command, options, callback) {
  const done = typeof options === 'function' ? options : callback
  if (done) queueMicrotask(() => done(new Error('net use disabled'), '', ''))
  return {
    on() {},
    kill() {},
    unref() {},
  }
}
syncBuiltinESMExports()

// esbuild 的 JS API 通过子进程服务运行，沙箱下不可用。
// 该构建脚本把 esbuild 导入重定向到只做 define 替换的内存 shim。
register(new URL('./esbuild-loader.mjs', import.meta.url), import.meta.url)

const root = fileURLToPath(new URL('..', import.meta.url))
const { build } = await import('vite')
const { default: vue } = await import('@vitejs/plugin-vue')

function typescriptInProcess() {
  return {
    name: 'typescript-in-process',
    enforce: 'pre',
    transform(code, id) {
      const [file, query = ''] = id.split('?')
      if (file.endsWith('.d.ts')) return null
      const isTypeScript = file.endsWith('.ts') || query.includes('lang.ts')
      if (!isTypeScript) return null
      const output = ts.transpileModule(code, {
        fileName: file,
        compilerOptions: {
          target: ts.ScriptTarget.ES2022,
          module: ts.ModuleKind.ESNext,
          moduleResolution: ts.ModuleResolutionKind.Bundler,
          isolatedModules: true,
          esModuleInterop: true,
          sourceMap: false,
        },
      })
      return { code: output.outputText, map: null }
    },
  }
}

await build({
  configFile: false,
  root,
  plugins: [typescriptInProcess(), vue()],
  esbuild: false,
  build: {
    outDir: 'dist',
    minify: false,
    cssMinify: false,
    target: 'es2022',
  },
})
