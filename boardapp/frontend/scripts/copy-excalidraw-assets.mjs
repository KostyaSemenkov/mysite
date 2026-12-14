// Копирует шрифты Excalidraw в public/, чтобы они раздавались с нашего домена.
// Строгий CSP «Досок» (font-src 'self') не пускает шрифты с CDN, поэтому
// ассеты самохостятся; запускается перед «npm run dev» и «npm run build».
import { cpSync, existsSync, mkdirSync, rmSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const src = join(root, 'node_modules', '@excalidraw', 'excalidraw', 'dist', 'prod', 'fonts')
const dest = join(root, 'public', 'excalidraw-assets', 'fonts')

if (!existsSync(src)) {
  console.error('[excalidraw] fonts not found:', src)
  process.exit(1)
}
rmSync(dest, { recursive: true, force: true })
mkdirSync(dest, { recursive: true })
cpSync(src, dest, { recursive: true })
console.log('[excalidraw] fonts copied to public/excalidraw-assets/fonts')
