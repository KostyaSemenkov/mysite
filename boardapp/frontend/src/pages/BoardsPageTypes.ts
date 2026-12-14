export interface BoardItem {
  id: string
  title: string
  kind?: string
}

export interface SharedBoardItem extends BoardItem {
  role: string
}

export interface BoardsList {
  own: BoardItem[]
  shared: SharedBoardItem[]
}
