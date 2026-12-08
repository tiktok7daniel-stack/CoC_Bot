import { useState } from "react"
import { createSortedRowModel, rowSortingFeature, sortFns, tableFeatures, useTable, type ColumnDef, type RowData, type SortingState } from "@tanstack/react-table"
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { cn } from "@/lib/utils"

const features = tableFeatures({ rowSortingFeature, sortedRowModel: createSortedRowModel(), sortFns })

export type Col<T extends RowData> = ColumnDef<typeof features, T, any>  // eslint-disable-line @typescript-eslint/no-explicit-any

/** A sortable table (TanStack Table v9 headless + shadcn Table markup). Click a header to sort; keyboard too. */
export function DataTable<T extends RowData>({ data, columns, onRow, selected, empty, className, rowKey, maxHeight }: {
  data: T[]; columns: Col<T>[]; onRow?: (row: T) => void; selected?: (row: T) => boolean; empty?: string
  className?: string; rowKey?: (row: T) => string; maxHeight?: number
}) {
  const [sorting, setSorting] = useState<SortingState>([])
  const table = useTable({ features, columns, data, state: { sorting }, onSortingChange: setSorting,
    getRowId: rowKey ? (r: T) => rowKey(r) : undefined })
  return (
    <div className={cn("overflow-auto rounded-xl ring-1 ring-border", className)} style={maxHeight ? { maxHeight } : undefined}>
      <Table className="text-[13px]">
        <TableHeader className="sticky top-0 z-10 bg-card/95 backdrop-blur supports-[backdrop-filter]:bg-card/80">
          {table.getHeaderGroups().map((g) => (
            <TableRow key={g.id} className="hover:bg-transparent">
              {g.headers.map((h) => {
                const can = h.column.getCanSort()
                const dir = h.column.getIsSorted()
                return (
                  <TableHead key={h.id} className="h-9 whitespace-nowrap text-[12px] font-medium text-muted-foreground"
                    aria-sort={dir === "asc" ? "ascending" : dir === "desc" ? "descending" : undefined}>
                    {h.isPlaceholder ? null : can ? (
                      <button type="button" onClick={h.column.getToggleSortingHandler()}
                        className="-mx-1 inline-flex items-center gap-1 rounded px-1 py-0.5 hover:text-foreground">
                        <table.FlexRender header={h} />
                        {dir === "asc" ? <ArrowUp className="size-3" /> : dir === "desc" ? <ArrowDown className="size-3" /> : <ChevronsUpDown className="size-3 opacity-40" />}
                      </button>
                    ) : <table.FlexRender header={h} />}
                  </TableHead>
                )
              })}
            </TableRow>
          ))}
        </TableHeader>
        <TableBody>
          {table.getRowModel().rows.length === 0 ? (
            <TableRow><TableCell colSpan={columns.length} className="h-24 text-center text-muted-foreground">{empty ?? "Nothing here yet."}</TableCell></TableRow>
          ) : table.getRowModel().rows.map((r) => (
            <TableRow key={r.id} onClick={onRow ? () => onRow(r.original) : undefined}
              data-state={selected?.(r.original) ? "selected" : undefined}
              tabIndex={onRow ? 0 : undefined} onKeyDown={onRow ? (e) => { if (e.key === "Enter") onRow(r.original) } : undefined}
              className={cn(onRow && "cursor-pointer")}>
              {r.getAllCells().map((c) => <TableCell key={c.id} className="py-2"><table.FlexRender cell={c} /></TableCell>)}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
