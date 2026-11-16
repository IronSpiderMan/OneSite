import * as React from 'react'
import { Empty, Select, Spin } from 'antd'

export interface SearchableSelectProps {
  value?: string | number | (string | number)[]
  onValueChange: (value: string | number | (string | number)[]) => void
  onLabelChange?: (label: string, value: string | number) => void
  placeholder?: string
  searchPlaceholder?: string
  emptyText?: string
  loadOptions: (query: string) => Promise<{ label: string; value: string | number; description?: string }[]>
  defaultLabel?: string
  valueLabels?: Record<string, string>
  disabled?: boolean
  debounceMs?: number
  optionsKey?: string | number
  multiple?: boolean
}

export function SearchableSelect({
  value,
  onValueChange,
  onLabelChange,
  placeholder = 'Select item...',
  emptyText = 'No item found.',
  loadOptions,
  defaultLabel,
  valueLabels,
  multiple = false,
  disabled = false,
  debounceMs = 0,
  optionsKey,
}: SearchableSelectProps) {
  const [options, setOptions] = React.useState<{ label: string; value: string | number; description?: string }[]>([])
  const [loading, setLoading] = React.useState(false)
  const requestId = React.useRef(0)
  React.useEffect(() => {
    requestId.current += 1
    setOptions([])
    setLoading(false)
  }, [optionsKey])

  const search = React.useCallback(async (query: string) => {
    const current = ++requestId.current
    setLoading(true)
    setOptions([])
    await new Promise(resolve => setTimeout(resolve, debounceMs))
    if (current !== requestId.current) return
    try {
      const result = await loadOptions(query)
      if (current === requestId.current) setOptions(result)
    } catch (error) {
      console.error("Failed to load options:", error)
      if (current === requestId.current) setOptions([])
    } finally {
      if (current === requestId.current) setLoading(false)
    }
  }, [loadOptions, debounceMs])

  React.useEffect(() => () => { requestId.current += 1 }, [])

  const mergedOptions = React.useMemo(() => {
    const seen = new Set(options.map((option) => String(option.value)))
    const selected = (Array.isArray(value) ? value : value === undefined || value === '' ? [] : [value])
      .filter((item) => !seen.has(String(item)))
      .map((item) => ({ value: item, label: valueLabels?.[String(item)] || defaultLabel || String(item) }))
    return [...selected, ...options]
  }, [defaultLabel, options, value, valueLabels])

  return (
    <Select
      disabled={disabled}
      showSearch
      allowClear
      mode={multiple ? 'multiple' : undefined}
      value={value === '' ? undefined : value as any}
      placeholder={placeholder}
      filterOption={false}
      onOpenChange={(open) => { if (open) void search('') }}
      onSearch={(query) => void search(query)}
      onChange={(next, option: any) => {
        onValueChange((next ?? (multiple ? [] : '')) as any)
        if (!multiple) onLabelChange?.(String(option?.label || ''), next ?? '')
      }}
      notFoundContent={loading ? <Spin size="small" /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText} />}
      options={mergedOptions}
      optionRender={(option) => (
        <div>
          <div>{option.data.label}</div>
          {option.data.description && <div className="text-xs text-muted-foreground">{option.data.description}</div>}
        </div>
      )}
      className="w-full"
    />
  )
}
