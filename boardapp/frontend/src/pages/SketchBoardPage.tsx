import { useCallback, useEffect, useRef, useState } from 'react'
import { Excalidraw, getSceneVersion, serializeAsJSON } from '@excalidraw/excalidraw'
import type {
  AppState,
  BinaryFiles,
  ExcalidrawImperativeAPI,
  ExcalidrawInitialDataState,
} from '@excalidraw/excalidraw/types'
import type { ExcalidrawElement } from '@excalidraw/excalidraw/element/types'
import '@excalidraw/excalidraw/index.css'
import axios from 'axios'
import { api, apiError } from '../api'
import ShareModal from '../components/ShareModal'
import SiteStrip from '../components/SiteStrip'

interface SceneResponse {
  scene: ExcalidrawInitialDataState | null
  version: number
  updatedAt: string | null
}

type SaveState = 'idle' | 'saving' | 'saved' | 'error' | 'conflict'

type Elements = readonly ExcalidrawElement[]

function fingerprint(elements: Elements, appState: Partial<AppState>, files: BinaryFiles): string {
  const version = getSceneVersion(elements as ExcalidrawElement[])
  const filesCount = Object.keys(files ?? {}).length
  const bg = String(appState?.viewBackgroundColor ?? '')
  const grid = String(appState?.gridSize ?? '')
  const gridOn = appState?.gridModeEnabled ? '1' : ''
  return `${version}|${filesCount}|${bg}|${grid}|${gridOn}`
}

/** Следит за эффективной темой сайта: meta color-scheme + системная настройка. */
function useEffectiveTheme(): 'light' | 'dark' {
  const read = (): 'light' | 'dark' => {
    const meta = document.querySelector('meta[name="color-scheme"]')
    const content = meta?.getAttribute('content') ?? 'light dark'
    if (content === 'dark') return 'dark'
    if (content === 'light') return 'light'
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  }
  const [theme, setTheme] = useState<'light' | 'dark'>(read)
  useEffect(() => {
    const meta = document.querySelector('meta[name="color-scheme"]')
    const observer = new MutationObserver(() => setTheme(read()))
    if (meta) observer.observe(meta, { attributes: true, attributeFilter: ['content'] })
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onMedia = () => setTheme(read())
    mq.addEventListener('change', onMedia)
    window.addEventListener('storage', onMedia)
    return () => {
      observer.disconnect()
      mq.removeEventListener('change', onMedia)
      window.removeEventListener('storage', onMedia)
    }
  }, [])
  return theme
}

const SAVE_DELAY_MS = 1000

export default function SketchBoardPage({
  boardId,
  title,
  role,
}: {
  boardId: string
  title: string
  role: string
}) {
  const editable = role === 'owner' || role === 'editor'
  const theme = useEffectiveTheme()
  const [initialData, setInitialData] = useState<ExcalidrawInitialDataState | null | undefined>(undefined)
  const [loadError, setLoadError] = useState('')
  const [saveState, setSaveState] = useState<SaveState>('idle')
  const [shareOpen, setShareOpen] = useState(false)

  const versionRef = useRef(0)
  const apiRef = useRef<ExcalidrawImperativeAPI | null>(null)
  const timerRef = useRef<number | undefined>(undefined)
  const savingRef = useRef(false)
  const conflictRef = useRef(false)
  const mountedRef = useRef(true)
  const awaitingBaselineRef = useRef(false)
  const lastSavedFpRef = useRef('')
  const latestRef = useRef<{
    elements: Elements
    appState: Partial<AppState>
    files: BinaryFiles
  } | null>(null)

  useEffect(() => {
    mountedRef.current = true
    return () => { mountedRef.current = false }
  }, [])

  // загрузка сцены при открытии доски
  useEffect(() => {
    let cancelled = false
    setInitialData(undefined)
    setLoadError('')
    setSaveState('idle')
    setShareOpen(false)
    conflictRef.current = false
    awaitingBaselineRef.current = false
    versionRef.current = 0
    lastSavedFpRef.current = ''
    latestRef.current = null
    api
      .get<SceneResponse>(`/api/boards/${boardId}/scene`)
      .then(({ data }) => {
        if (cancelled) return
        versionRef.current = data.version
        const scene = data.scene
        const elements = ((scene?.elements ?? []) as unknown) as Elements
        const appState = ((scene?.appState ?? {}) as unknown) as Partial<AppState>
        const files = ((scene?.files ?? {}) as unknown) as BinaryFiles
        latestRef.current = { elements, appState, files }
        lastSavedFpRef.current = fingerprint(elements, appState, files)
        // у новой доски Excalidraw при монтировании присылает onChange с дефолтным
        // appState — запоминаем его как базу, чтобы не сохранять пустую сцену
        if (data.scene === null) awaitingBaselineRef.current = true
        setInitialData(scene ?? {})
        if (data.version > 0) setSaveState('saved')
      })
      .catch((err) => {
        if (!cancelled) setLoadError(apiError(err))
      })
    return () => { cancelled = true }
  }, [boardId])

  const saveNow = useCallback(async () => {
    if (!editable || conflictRef.current || savingRef.current) return
    const latest = latestRef.current
    if (!latest) return
    const fp = fingerprint(latest.elements, latest.appState, latest.files)
    if (fp === lastSavedFpRef.current) return
    savingRef.current = true
    if (mountedRef.current) setSaveState('saving')
    try {
      const scene = JSON.parse(
        serializeAsJSON(latest.elements, latest.appState as AppState, latest.files, 'local'),
      ) as ExcalidrawInitialDataState
      const { data } = await api.put<SceneResponse>(`/api/boards/${boardId}/scene`, {
        scene,
        baseVersion: versionRef.current,
      })
      versionRef.current = data.version
      lastSavedFpRef.current = fp
      if (mountedRef.current) setSaveState('saved')
    } catch (err) {
      if (axios.isAxiosError(err) && err.response?.status === 409) {
        conflictRef.current = true
        if (mountedRef.current) setSaveState('conflict')
      } else if (mountedRef.current) {
        setSaveState('error')
      }
    } finally {
      savingRef.current = false
      // пока шло сохранение, могли появиться новые изменения — досылаем следующим шагом
      const current = latestRef.current
      if (
        editable && !conflictRef.current && current
        && fingerprint(current.elements, current.appState, current.files) !== lastSavedFpRef.current
      ) {
        window.clearTimeout(timerRef.current)
        timerRef.current = window.setTimeout(() => { void saveNow() }, SAVE_DELAY_MS)
      }
    }
  }, [boardId, editable])

  const scheduleSave = useCallback(() => {
    if (!editable || conflictRef.current) return
    window.clearTimeout(timerRef.current)
    timerRef.current = window.setTimeout(() => { void saveNow() }, SAVE_DELAY_MS)
  }, [editable, saveNow])

  // дослать последние правки при уходе со страницы/сворачивании вкладки
  useEffect(() => {
    const onHide = () => {
      if (document.visibilityState === 'hidden') void saveNow()
    }
    document.addEventListener('visibilitychange', onHide)
    window.addEventListener('pagehide', onHide)
    return () => {
      document.removeEventListener('visibilitychange', onHide)
      window.removeEventListener('pagehide', onHide)
      window.clearTimeout(timerRef.current)
    }
  }, [saveNow])

  const onChange = useCallback(
    (elements: Elements, appState: AppState, files: BinaryFiles) => {
      latestRef.current = { elements, appState, files }
      if (!editable || conflictRef.current) return
      const fp = fingerprint(elements, appState, files)
      if (awaitingBaselineRef.current) {
        // событие монтирования Excalidraw — не пользовательское изменение
        awaitingBaselineRef.current = false
        lastSavedFpRef.current = fp
        return
      }
      if (fp === lastSavedFpRef.current) return
      scheduleSave()
    },
    [editable, scheduleSave],
  )

  const statusText =
    !editable
      ? 'Только просмотр'
      : saveState === 'saving'
        ? 'Сохранение…'
        : saveState === 'saved'
          ? 'Сохранено'
          : saveState === 'error'
            ? 'Не удалось сохранить — попробуем ещё раз при следующем изменении'
            : ''

  return (
    <main className="editor-with-strip">
      <SiteStrip title={title || 'Скетч'} />
      <div className="sketch-wrap">
        <div className="sketch-bar">
          <span
            className={`sketch-status${saveState === 'error' || saveState === 'conflict' ? ' is-error' : ''}`}
            role="status"
            aria-live="polite"
          >
            {statusText}
          </span>
          {saveState === 'error' && editable && (
            <button type="button" className="btn ghost" onClick={() => { void saveNow() }}>
              Повторить
            </button>
          )}
          {role === 'owner' && (
            <button
              type="button"
              className="btn"
              aria-haspopup="dialog"
              onClick={() => setShareOpen(true)}
            >
              Поделиться
            </button>
          )}
        </div>
        {saveState === 'conflict' && (
          <div className="sketch-conflict" role="alert">
            <span>Доску изменили в другом окне. Обновите страницу, чтобы увидеть свежую версию.</span>
            <button type="button" className="btn" onClick={() => window.location.reload()}>
              Обновить
            </button>
          </div>
        )}
        {loadError && (
          <div className="page">
            <p className="error page-error" role="alert">{loadError}</p>
          </div>
        )}
        {initialData !== undefined && !loadError && (
          <div className="sketch-canvas">
            <Excalidraw
              initialData={initialData ?? {}}
              onChange={onChange}
              excalidrawAPI={(api) => { apiRef.current = api }}
              theme={theme}
              langCode="ru-RU"
              viewModeEnabled={!editable}
              UIOptions={{
                canvasActions: {
                  toggleTheme: false,
                  loadScene: false,
                  saveToActiveFile: false,
                },
              }}
            />
          </div>
        )}
        {shareOpen && <ShareModal boardId={boardId} onClose={() => setShareOpen(false)} />}
      </div>
    </main>
  )
}
