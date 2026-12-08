/**
 * 构建入口：
 * 1. 正常环境使用标准 Vite 构建（esbuild 子进程可用）。
 * 2. 在禁止带管道子进程的受限环境中，切换到内存 shim 的兼容构建。
 *
 * 该文件只影响构建方式，不改变应用代码或接口契约。
 */

import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const configFile = fileURLToPath(new URL('../vite.config.ts', import.meta.url))

function canSpawnWithPipes() {
  try {
    const result = spawnSync(process.execPath, ['-e', '0'], {
      stdio: 'pipe',
      timeout: 15000,
    })
    return !result.error && result.status === 0
  } catch {
    return false
  }
}

if (canSpawnWithPipes()) {
  const { build } = await import('vite')
  await build({ root, configFile })
} else {
  console.warn(
    '[build] 当前环境禁止带管道的子进程（esbuild 服务不可用），使用沙箱兼容构建：产物未压缩，功能一致。',
  )
  await import('./build-sandbox.mjs')
}
