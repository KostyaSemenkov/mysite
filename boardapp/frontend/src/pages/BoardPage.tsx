import { lazy, Suspense, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, apiError } from '../api'

// Редакторы — самые тяжёлые части приложения; грузим только тот, что нужен типу доски.
const BoardEditorPage = lazy(() => import('./BoardEditorPage'))
const SketchBoardPage = lazy(() => import('./SketchBoardPage'))

interface BoardInfo {
  id: string
  title: string
  kind: string
  role: string
}

/**
 * Маршрут /board/:id: сначала узнаёт тип доски и роль, затем отдаёт
 * структурный редактор (React Flow) или скетч (Excalidraw).
 */
export default function BoardPage() {
  const { id } = useParams<{ id: string }>()
  const [info, setInfo] = useState<BoardInfo | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!id) return
    let cancelled = false
    setInfo(null)
    setError('')
    api
      .get(`/api/boards/${id}`)
      .then(({ data }) => {
        if (cancelled) return
        const board = data.board as { id: string; title: string; kind?: string; role: string }
        setInfo({
          id: board.id,
          title: board.title,
          kind: board.kind ?? 'flow',
          role: board.role,
        })
      })
      .catch((err) => {
        if (!cancelled) setError(apiError(err))
      })
    return () => {
      cancelled = true
    }
  }, [id])

  if (error) {
    return (
      <div className="page">
        <p className="error page-error" role="alert">{error}</p>
        <Link to="/" className="btn ghost">← Мои доски</Link>
      </div>
    )
  }
  if (!info) return <div className="page hint">Открываем доску…</div>
  return (
    <Suspense fallback={<div className="page hint">Открываем доску…</div>}>
      {info.kind === 'sketch'
        ? <SketchBoardPage boardId={info.id} title={info.title} role={info.role} />
        : <BoardEditorPage />}
    </Suspense>
  )
}
