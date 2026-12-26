import {
  Boxes, Braces, LayoutDashboard, MessageSquareText, Radar, Route, type LucideIcon,
} from 'lucide-react'

/** The parts of a repository, in the order of the sidebar. The key is the end of the address. */
export const SECTIONS: { key: string; text: string; icon: LucideIcon }[] = [
  { key: '', text: 'Overview', icon: LayoutDashboard },
  { key: 'architecture', text: 'Architecture explorer', icon: Boxes },
  { key: 'code', text: 'Code explorer', icon: Braces },
  { key: 'flows', text: 'Execution flows', icon: Route },
  { key: 'impact', text: 'Impact analyzer', icon: Radar },
  { key: 'assistant', text: 'Assistant', icon: MessageSquareText },
]
