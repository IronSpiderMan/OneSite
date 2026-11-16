import * as React from "react"
import { Check, ChevronsUpDown, Loader2, X } from "lucide-react"
import { cn } from "../../lib/utils"
import { Button } from "./button"
import { Badge } from "./badge"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "./command"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "./popover"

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
  multiple?: boolean
  disabled?: boolean
  debounceMs?: number
  optionsKey?: string | number
}

export function SearchableSelect({
  value,
  onValueChange,
  onLabelChange,
  placeholder = "Select item...",
  searchPlaceholder = "Search...",
  emptyText = "No item found.",
  loadOptions,
  defaultLabel,
  valueLabels,
  multiple = false,
  disabled = false,
  debounceMs = 0,
  optionsKey
}: SearchableSelectProps) {
  const [open, setOpen] = React.useState(false)
  const [selectedLabel, setSelectedLabel] = React.useState<string>(defaultLabel || "")
  const [selectedItems, setSelectedItems] = React.useState<{ label: string; value: string | number }[]>([])
  const [options, setOptions] = React.useState<{ label: string; value: string | number; description?: string }[]>([])
  const [loading, setLoading] = React.useState(false)
  const requestId = React.useRef(0)
  React.useEffect(() => () => { requestId.current += 1 }, [])
  const previousOptionsKey = React.useRef(optionsKey)

  React.useEffect(() => {
    if (previousOptionsKey.current === optionsKey) return
    requestId.current += 1
    setLoading(false)
    previousOptionsKey.current = optionsKey
    setOptions([])
    setSelectedLabel("")
    setOpen(false)
  }, [optionsKey])
  
  // Initial load or when opened
  React.useEffect(() => {
    if (open) {
      handleSearch("")
    }
  }, [open])

  // Handle search with debounce
  const handleSearch = async (query: string) => {
    const current = ++requestId.current
    setLoading(true)
    setOptions([])
    await new Promise(resolve => setTimeout(resolve, debounceMs))
    if (current !== requestId.current) return
    try {
      const results = await loadOptions(query)
      if (current === requestId.current) setOptions(results)
    } catch (error) {
      console.error("Failed to load options:", error)
      if (current === requestId.current) setOptions([])
    } finally {
      if (current === requestId.current) setLoading(false)
    }
  }

  // Update label/items when value changes
  React.useEffect(() => {
    if (multiple) {
        if (Array.isArray(value) && value.length > 0) {
            // Reconstruct selected items from options if possible
            // Note: If options are not loaded yet, we might miss labels. 
            // In a real app, we might need to fetch selected items by ID.
            // For MVP, we rely on options being populated or just showing ID/unknown if missing.
            const newSelectedItems = (value as (string|number)[]).map(v => {
                const found = options.find(o => String(o.value) === String(v))
                // If we have existing selectedItems, try to find label there too to preserve it
                const existing = selectedItems.find(i => String(i.value) === String(v))
                return {
                    value: v,
                    label: valueLabels?.[String(v)] || found?.label || existing?.label || String(v)
                }
            })
            // Only update if different length or values to avoid infinite loop
            if (JSON.stringify(newSelectedItems) !== JSON.stringify(selectedItems)) {
                 setSelectedItems(newSelectedItems)
            }
        } else {
            setSelectedItems([])
        }
    } else {
        if (value !== undefined && value !== '') {
            const found = options.find(o => String(o.value) === String(value))
            const nextLabel = found?.label
                || valueLabels?.[String(value)]
                || defaultLabel
                || String(value)
            if (selectedLabel !== nextLabel) {
                setSelectedLabel(nextLabel)
            }
        } else {
            setSelectedLabel("")
        }
    }
  }, [value, options, defaultLabel, valueLabels, multiple, selectedLabel])

  const handleSelect = (optionValue: string | number, optionLabel: string) => {
    if (multiple) {
        const currentValues = Array.isArray(value) ? value : []
        const isSelected = currentValues.some(v => String(v) === String(optionValue))
        let newValues
        if (isSelected) {
            newValues = currentValues.filter(v => String(v) !== String(optionValue))
        } else {
            newValues = [...currentValues, optionValue]
        }
        onValueChange(newValues)
        // Keep open for multiple selection
    } else {
        onValueChange(optionValue)
        setSelectedLabel(optionLabel)
        onLabelChange?.(optionLabel, optionValue)
        setOpen(false)
    }
  }

  const handleRemove = (e: React.MouseEvent, itemValue: string | number) => {
      e.stopPropagation()
      if (multiple && Array.isArray(value)) {
          const newValues = value.filter(v => String(v) !== String(itemValue))
          onValueChange(newValues)
      }
  }

  const handleClear = (e: React.MouseEvent | React.PointerEvent) => {
    e.stopPropagation()
    e.preventDefault()
    if (disabled) return
    onValueChange('')
    setSelectedLabel('')
    onLabelChange?.('', '')
  }

  const hasValue = !multiple && selectedLabel && value !== undefined && value !== ''

  return (
    <div className="relative min-w-0 w-full">
    <Popover open={open} onOpenChange={(nextOpen) => !disabled && setOpen(nextOpen)}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="outline"
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          className={cn(
            "min-w-0 w-full justify-between overflow-hidden font-normal hover:bg-background hover:text-foreground",
            hasValue ? "pr-8" : "",
            multiple && selectedItems.length > 0 ? "h-auto py-2" : ""
          )}
        >
            {multiple ? (
                selectedItems.length > 0 ? (
                    <div className="flex min-w-0 flex-wrap gap-1.5 overflow-hidden">
                        {selectedItems.map(item => (
                            <Badge key={item.value} variant="default" className="mr-1 max-w-full min-w-0 border-primary-foreground/20 px-3 py-1 text-sm shadow-sm">
                                <span className="truncate">{item.label}</span>
                                <X
                                    className="ml-1.5 h-3.5 w-3.5 shrink-0 cursor-pointer opacity-70 hover:opacity-100"
                                    onClick={(e) => handleRemove(e, item.value)}
                                />
                            </Badge>
                        ))}
                    </div>
                ) : (
                    <span className="truncate">{placeholder}</span>
                )
            ) : (
                <span className="truncate">{selectedLabel || placeholder}</span>
            )}
          {!hasValue && <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-[var(--radix-popover-trigger-width)] max-w-[calc(100vw-2rem)] overflow-hidden p-0" align="start" collisionPadding={8}>
        <Command
          shouldFilter={false}
          className="h-auto"
          style={{ maxHeight: "min(24rem, var(--radix-popover-content-available-height))" }}
        >
          <div className="shrink-0">
          <CommandInput 
            placeholder={searchPlaceholder} 
            onValueChange={(val) => handleSearch(val)} 
          />
          </div>
          <CommandList className="min-h-0 flex-1 overscroll-contain">
          <CommandEmpty>
            {loading ? <Loader2 className="h-4 w-4 animate-spin mx-auto" /> : emptyText}
          </CommandEmpty>
          <CommandGroup>
            {options.map((option) => {
                const isSelected = multiple 
                    ? Array.isArray(value) && value.some(v => String(v) === String(option.value))
                    : String(value) === String(option.value)
                
                return (
                  <CommandItem
                    key={option.value}
                    value={String(option.value)}
                    onSelect={() => handleSelect(option.value, option.label)}
                  >
                    <Check
                      className={cn(
                        "mr-2 h-4 w-4",
                        isSelected ? "opacity-100" : "opacity-0"
                      )}
                    />
                    <div className="flex min-w-0 flex-1 flex-col">
                        <span className="truncate" title={option.label}>{option.label}</span>
                        {option.description && (
                            <span className="text-xs text-muted-foreground">{option.description}</span>
                        )}
                    </div>
                  </CommandItem>
                )
            })}
          </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
    {hasValue && !disabled && (
        <X
            className="absolute right-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 shrink-0 cursor-pointer text-muted-foreground hover:text-foreground z-10"
            onClick={handleClear}
            onPointerDown={handleClear}
        />
    )}
    </div>
  )
}
