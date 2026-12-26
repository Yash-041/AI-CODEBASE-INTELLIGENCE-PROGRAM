import dockerfile from 'highlight.js/lib/languages/dockerfile'
import powershell from 'highlight.js/lib/languages/powershell'
import scala from 'highlight.js/lib/languages/scala'
import { common, createLowlight } from 'lowlight'

const lowlight = createLowlight({ ...common, dockerfile, powershell, scala })

// Names from the scanner that the highlighter knows under another name.
const NAMES: Record<string, string> = {
  'C++': 'cpp', 'C#': 'csharp', HTML: 'xml', Vue: 'xml', Svelte: 'xml', Shell: 'bash', TOML: 'ini',
  'Jupyter Notebook': 'json',
}

export type Token = { text: string; look?: string }
type Tree = ReturnType<typeof lowlight.highlight>['children'][number]

/** The tokens of each line, or null if the language is not known. */
export function highlight(content: string, language: string): Token[][] | null {
  const name = NAMES[language] ?? language.toLowerCase()
  if (!lowlight.registered(name)) return null
  const lines: Token[][] = [[]]
  const walk = (node: Tree, look?: string) => {
    if (node.type === 'text')
      node.value.split('\n').forEach((text, i) => {
        if (i > 0) lines.push([])
        if (text) lines.at(-1)!.push({ text, look })
      })
    else if (node.type === 'element') {
      const own = (node.properties.className as string[] | undefined)?.join(' ')
      for (const child of node.children) walk(child as Tree, own ?? look)
    }
  }
  for (const node of lowlight.highlight(name, content).children) walk(node)
  return lines
}
