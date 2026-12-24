import { Markdown } from '@tiptap/markdown'
import { EditorContent, useEditor } from '@tiptap/react'
import StarterKit from '@tiptap/starter-kit'
import { useEffect, type ReactNode } from 'react'
import { ToggleButton, Toolbar, Tooltip, TooltipTrigger } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { BoldIcon, ItalicIcon, ListIcon, OrderedListIcon } from '../app/icons'

/**
 * Texto enriquecido de una nota: TipTap que lee y escribe Markdown (CommonMark). Lo que se
 * guarda es Markdown dentro del sobre cifrado; al mostrarlo se sanitiza (notes/markdown.ts).
 */
export function RichText(p: { id: string; label: string; error?: string; value: string; onChange: (md: string) => void }) {
  const { id, label, error, value, onChange } = p
  const { t } = useTranslation()
  const attributes = (invalid: boolean): Record<string, string> => ({
    id,
    role: 'textbox',
    'aria-multiline': 'true',
    'aria-label': label,
    class: 'texto-rico',
    ...(invalid && { 'aria-invalid': 'true', 'aria-describedby': `${id}-error` }),
  })
  const editor = useEditor({
    extensions: [StarterKit.configure({ link: { openOnClick: false, autolink: false } }), Markdown],
    content: value,
    contentType: 'markdown',
    editorProps: {
      attributes: attributes(Boolean(error)),
    },
    onUpdate: ({ editor: e }) => onChange(e.getMarkdown()),
  })
  // TipTap fija los atributos al crearse: al aparecer o irse el error hay que reponerlos.
  useEffect(() => {
    editor?.setOptions({ editorProps: { attributes: attributes(Boolean(error)) } })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editor, error])
  if (!editor) return null
  const tool = (name: string, icon: ReactNode, active: boolean, run: () => void) => (
    <TooltipTrigger>
      <ToggleButton className="herramienta" aria-label={name} isSelected={active} onChange={run}>
        {icon}
      </ToggleButton>
      <Tooltip className="tooltip">{name}</Tooltip>
    </TooltipTrigger>
  )
  return (
    <div className="editor-rico" data-invalido={error ? true : undefined}>
      <Toolbar aria-label={t('nota.formato')} className="herramientas">
        {tool(t('nota.negritas'), <BoldIcon />, editor.isActive('bold'), () => editor.chain().focus().toggleBold().run())}
        {tool(t('nota.cursiva'), <ItalicIcon />, editor.isActive('italic'), () => editor.chain().focus().toggleItalic().run())}
        {tool(t('nota.lista'), <ListIcon />, editor.isActive('bulletList'), () => editor.chain().focus().toggleBulletList().run())}
        {tool(t('nota.numerada'), <OrderedListIcon />, editor.isActive('orderedList'), () => editor.chain().focus().toggleOrderedList().run())}
      </Toolbar>
      <EditorContent editor={editor} />
    </div>
  )
}
