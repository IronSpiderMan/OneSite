import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import type { TFunction } from "i18next"
import { Download, FileDown, Upload } from "lucide-react"
import { toast } from "sonner"
import { Button } from "./button"
import { normalizeJsonModelValue, validateJsonModelValue } from "./json-model-editor"
import type { JsonFieldSchema, JsonModelSchema } from "./json-model-editor"

type Row = Record<string, unknown>

type Column = {
  name: string
  header: string
  type: string
  permissions: Record<string, string>
}

type Config = {
  importColumns?: Column[]
  exportColumns?: Column[]
  importKey?: string
  templateInToolbar?: boolean
}

type Props = {
  name: string
  config: Config
  schema: JsonModelSchema
  role: string
  permissions: string
  removePermission: "d" | "u"
  getRows: () => Row[] | undefined
  setRows: (rows: Row[]) => void
  downloadTemplate?: () => Promise<void>
}

const isBlank = (value: unknown) => value == null || value === ""
const cellKey = (value: unknown) => isBlank(value) ? undefined : String(value)

function readCell(value: unknown, column: Column, field?: JsonFieldSchema): unknown {
  if (isBlank(value)) return null
  const type = column.type
  if (type === "int" || type === "float") {
    const text = String(value).trim()
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(text)) throw new Error()
    const number = Number(text)
    if (!Number.isFinite(number) || (type === "int" && !Number.isSafeInteger(number))) throw new Error()
    return number
  }
  if (type === "bool") {
    const text = String(value).trim().toLowerCase()
    if (text === "true" || text === "1") return true
    if (text === "false" || text === "0") return false
    throw new Error()
  }
  if (type.startsWith("List[") || type.startsWith("Dict[")) {
    const parsed = JSON.parse(String(value))
    if (type.startsWith("List[") ? !Array.isArray(parsed) : !parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error()
    }
    const options = field?.enumValues
    if (options && parsed.some((item: unknown) => !options.some((option) => String(option) === String(item)))) {
      throw new Error()
    }
    return parsed
  }
  if (field?.enumValues) {
    const option = field.enumValues.find((candidate) => String(candidate) === String(value))
    if (option === undefined) throw new Error()
    return option
  }
  return String(value)
}

export function mergeImportedRows(
  sheet: unknown[][],
  current: Row[],
  columns: Column[],
  keyColumn: Column,
  schema: JsonModelSchema,
  role: string,
  t: TFunction,
): { rows: Row[]; count: number } {
  const [headers = [], ...data] = sheet
  const lookup = new Map(columns.map((column) => [column.header, column]))
  const schemaByName = new Map(schema.fields.map((field) => [field.name, field]))
  const seenHeaders = new Set<string>()
  const included = headers.map((value) => {
    const header = String(value ?? "").trim()
    const column = lookup.get(header)
    if (!column || seenHeaders.has(header)) {
      throw new Error(t("import.inline_bad_header", { column: header || "—" }))
    }
    seenHeaders.add(header)
    return column
  })
  const keyIndex = included.indexOf(keyColumn)
  if (keyIndex < 0) throw new Error(t("import.inline_missing_key", { column: keyColumn.header }))

  const positions = new Map<string, number>()
  const duplicateKey = (value: string) =>
    new Error(t("import.inline_duplicate_key", { column: keyColumn.header, value }))
  current.forEach((row, index) => {
    const key = cellKey(row[keyColumn.name])
    if (key === undefined) return
    if (positions.has(key)) throw duplicateKey(key)
    positions.set(key, index)
  })

  const rows = [...current]
  const imported = new Set<string>()
  const defaults = Object.fromEntries(schema.fields
    .filter((field) => field.name && field.default !== undefined)
    .map((field) => [field.name, field.default]))
  data.forEach((cells, index) => {
    if (cells.every(isBlank)) return
    const row = index + 2
    const readColumn = (column: Column, value: unknown) => {
      try {
        return readCell(value, column, schemaByName.get(column.name))
      } catch {
        throw new Error(t("import.inline_bad_cell", { row, column: column.header }))
      }
    }
    const key = cellKey(readColumn(keyColumn, cells[keyIndex]))
    if (key === undefined) throw new Error(t("import.inline_bad_cell", { row, column: keyColumn.header }))
    if (imported.has(key)) throw duplicateKey(key)
    imported.add(key)

    const position = positions.get(key)
    const previous = position === undefined ? defaults : current[position]
    const permission = previous.id == null ? "c" : "u"
    const changes = Object.fromEntries(included.map((column, columnIndex) => {
      if (!(column.permissions[role] || "").includes(permission)) {
        throw new Error(t("import.inline_bad_header", { column: column.header }))
      }
      return [column.name, readColumn(column, cells[columnIndex])]
    }))
    const next = normalizeJsonModelValue(schema, { ...previous, ...changes })
    const validation = validateJsonModelValue(schema, next)
    if (validation !== true) throw new Error(t("import.inline_invalid_row", { row, reason: validation }))
    if (position === undefined) rows.push(next)
    else rows[position] = next
  })
  if (imported.size === 0) throw new Error(t("import.inline_no_rows"))
  return { rows, count: imported.size }
}

export function InlineRelationIO({
  name, config, schema, role, permissions, removePermission, getRows, setRows, downloadTemplate,
}: Props) {
  const { t } = useTranslation()
  const input = useRef<HTMLInputElement>(null)
  const mounted = useRef(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const importColumns = (config.importColumns ?? []).filter((column) => /[cu]/.test(column.permissions[role] || ""))
  const exportColumns = (config.exportColumns ?? []).filter((column) => (column.permissions[role] || "").includes("r"))
  const keyColumn = importColumns.find((column) => column.name === config.importKey && (column.permissions[role] || "").includes("r"))
  const canImport = keyColumn && ["c", "u", removePermission].every((permission) => permissions.includes(permission))
  const canExport = exportColumns.length > 0 && permissions.includes("r")

  const loadFile = async (file: File) => {
    if (!canImport || busy) return
    setBusy(true)
    try {
      const xlsx = await import("xlsx")
      const workbook = xlsx.read(await file.arrayBuffer(), { type: "array", raw: true, codepage: 65001 })
      const worksheet = workbook.Sheets[workbook.SheetNames[0]]
      const sheet = worksheet ? xlsx.utils.sheet_to_json<unknown[]>(worksheet, { header: 1, defval: null }) : []
      if (!mounted.current) return
      const { rows, count } = mergeImportedRows(sheet, getRows() ?? [], importColumns, keyColumn, schema, role, t)
      setRows(rows)
      toast.success(t("import.inline_loaded", { count }))
    } catch (error) {
      if (mounted.current) toast.error(t("import.inline_invalid", {
        reason: error instanceof Error ? error.message : String(error),
      }))
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  const saveWorkbook = async (template: boolean) => {
    setBusy(true)
    try {
      const xlsx = await import("xlsx")
      if (!mounted.current) return
      if (template && downloadTemplate) {
        await downloadTemplate()
        return
      }
      const columns = template ? importColumns : exportColumns
      const rows = template ? [] : getRows() ?? []
      const worksheet = xlsx.utils.aoa_to_sheet([
        columns.map((column) => column.header),
        ...rows.map((row) => columns.map(({ name: field }) => {
          const value = row[field]
          return value !== null && typeof value === "object" ? JSON.stringify(value) : value
        })),
      ])
      const workbook = xlsx.utils.book_new()
      xlsx.utils.book_append_sheet(workbook, worksheet, "Data")
      xlsx.writeFile(workbook, template ? `${name}_template.xlsx` : `${name}.xlsx`)
    } catch {
      if (mounted.current) toast.error(t(template ? "import.template_download_failed" : "common.export_failed"))
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  if (!canImport && !canExport) return null

  return (
    <div className="flex flex-wrap items-center gap-2 py-1">
      {canImport && (
        <>
          <input
            ref={input}
            type="file"
            accept=".xlsx,.csv"
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0]
              event.target.value = ""
              if (file) void loadFile(file)
            }}
          />
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => input.current?.click()}>
            <Upload className="mr-2 h-4 w-4" /> {t("common.import")}
          </Button>
          {config.templateInToolbar && (
            <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void saveWorkbook(true)}>
              <FileDown className="mr-2 h-4 w-4" /> {t("import.download_template")}
            </Button>
          )}
        </>
      )}
      {canExport && (
        <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void saveWorkbook(false)}>
          <Download className="mr-2 h-4 w-4" /> {t("common.export")}
        </Button>
      )}
    </div>
  )
}
