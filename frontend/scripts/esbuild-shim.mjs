/**
 * DSH Windows 沙箱下 esbuild 子进程不可用。
 * 该 shim 只实现 Vite 构建中实际用到的 define 替换与错误格式化。
 */

export const version = '0.0.0-sandbox-shim'

function escapeRegExp(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

export async function transform(code, options = {}) {
  let output = code
  const defines = options.define ?? {}
  // 长键优先：process.env.NODE_ENV 必须先于 process.env 替换，避免生成 `{}.NODE_ENV`。
  const entries = Object.entries(defines).sort((a, b) => b[0].length - a[0].length)
  for (const [key, replacement] of entries) {
    const pattern = new RegExp(`\\b${escapeRegExp(key)}\\b`, 'g')
    output = output.replace(pattern, () => String(replacement))
  }
  return { code: output, map: '', warnings: [] }
}

export async function build() {
  throw new Error('esbuild build API is not available in the sandbox shim')
}

export async function formatMessages(messages = []) {
  return messages.map((message) =>
    typeof message === 'string' ? message : message.text ?? String(message),
  )
}

export default { version, transform, build, formatMessages }
