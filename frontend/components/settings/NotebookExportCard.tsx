"use client"

import { useEffect, useRef, useState } from "react"
import { BookOpenText, CheckCircle2, Download, Loader2, RefreshCw, XCircle } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { SectionHeader } from "@/components/ui/section-header"
import {
  downloadNotebookExport,
  getNotebookExportStatus,
  startNotebookExport,
  type NotebookExportFileContent,
  type NotebookExportStatus,
} from "@/lib/api"

const POLL_INTERVAL_MS = 500

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const kb = bytes / 1024
  if (kb < 1024) return `${kb.toFixed(1)} KB`
  return `${(kb / 1024).toFixed(2)} MB`
}

function triggerMarkdownDownload(file: NotebookExportFileContent): void {
  const blob = new Blob([file.content], { type: "text/markdown;charset=utf-8" })
  const url = URL.createObjectURL(blob)
  const link = document.createElement("a")
  link.href = url
  link.download = file.filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  URL.revokeObjectURL(url)
}

/**
 * On-demand NotebookLM export card (see specs/notebook-export.md).
 * Starts a real-time backend job, polls progress until complete, and downloads
 * the sanitized Markdown file(s) directly in the browser.
 */
export function NotebookExportCard() {
  const [status, setStatus] = useState<NotebookExportStatus>({
    status: "idle",
    progress: 0,
    step: "",
  })
  const [starting, setStarting] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState<string | null>(null)
  // Tracks runs triggered in this tab so auto-download fires once on completion,
  // never unexpectedly when mounting with an older completed export.
  const autoDownloadPendingRef = useRef(false)
  const cachedFilesRef = useRef<NotebookExportFileContent[] | null>(null)

  useEffect(() => {
    let active = true
    getNotebookExportStatus()
      .then((s) => {
        if (active && s) setStatus(s)
      })
      .catch(() => {
        // Keep idle state if status endpoint cannot be reached on mount.
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    if (status.status !== "running") return
    let cancelled = false
    const id = setInterval(async () => {
      try {
        const next = await getNotebookExportStatus()
        if (cancelled || !next) return
        setStatus(next)
        if (next.status !== "running") {
          clearInterval(id)
        }
        if (next.status === "done" && autoDownloadPendingRef.current) {
          autoDownloadPendingRef.current = false
          setDownloading(true)
          setDownloadError(null)
          try {
            const payload = await downloadNotebookExport()
            cachedFilesRef.current = payload.files
            if (payload.files.length === 1) {
              triggerMarkdownDownload(payload.files[0])
            }
          } catch {
            if (!cancelled) {
              setDownloadError("Export finished, but the download failed. Click Download to retry.")
            }
          } finally {
            if (!cancelled) setDownloading(false)
          }
        }
      } catch {
        // Ignore transient poll errors while the export continues running.
      }
    }, POLL_INTERVAL_MS)

    return () => {
      cancelled = true
      clearInterval(id)
    }
  }, [status.status])

  async function handleStart() {
    setStarting(true)
    setDownloadError(null)
    cachedFilesRef.current = null
    autoDownloadPendingRef.current = true
    try {
      const next = await startNotebookExport()
      setStatus(next)
    } catch {
      autoDownloadPendingRef.current = false
      setStatus({
        status: "error",
        progress: 0,
        step: "Export failed",
        error: "Could not start the export. Please try again.",
      })
    } finally {
      setStarting(false)
    }
  }

  async function fetchFiles(): Promise<NotebookExportFileContent[] | null> {
    if (cachedFilesRef.current) return cachedFilesRef.current
    setDownloading(true)
    setDownloadError(null)
    try {
      const payload = await downloadNotebookExport()
      cachedFilesRef.current = payload.files
      return payload.files
    } catch {
      setDownloadError("The export could not be downloaded (it may have expired). Generate a new export.")
      return null
    } finally {
      setDownloading(false)
    }
  }

  async function handleDownloadFile(filename?: string) {
    const files = await fetchFiles()
    if (!files || files.length === 0) return
    if (filename) {
      const match = files.find((f) => f.filename === filename)
      if (match) triggerMarkdownDownload(match)
      return
    }
    for (const file of files) {
      triggerMarkdownDownload(file)
    }
  }

  const isRunning = status.status === "running"
  const pct = Math.max(0, Math.min(100, status.progress ?? 0))
  const summary = status.summary

  return (
    <Card className="p-6">
      <SectionHeader icon={BookOpenText} title="NotebookLM Export" className="mb-2" />
      <p className="text-sm text-text-muted mb-4">
        Generate a clean, secret-free Markdown snapshot of your library across all platforms, taste
        profile, library patterns, recommendations, written reviews, notes, and chat history. Large
        exports are automatically split into ~500 KB parts for NotebookLM.
      </p>

      {isRunning && (
        <div className="mb-4 space-y-2 rounded-lg border border-bg-border bg-bg-base p-4">
          <div className="flex items-center justify-between gap-2 text-xs text-text-secondary">
            <span className="flex items-center gap-2 min-w-0">
              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-purple-400" />
              <span className="truncate">{status.step || "Preparing export..."}</span>
            </span>
            <span className="shrink-0 font-medium text-text-primary">{pct}%</span>
          </div>
          <Progress
            value={pct}
            size="md"
            color="purple"
            aria-label="NotebookLM export progress"
          />
        </div>
      )}

      {status.status === "error" && (
        <div
          role="alert"
          className="mb-4 flex items-center gap-2 rounded-lg border border-danger-600/20 bg-danger-600/10 px-3 py-2 text-sm text-danger-300"
        >
          <XCircle className="h-4 w-4 shrink-0 text-danger-400" />
          <span>{status.error || "Could not generate the export right now."}</span>
        </div>
      )}

      {downloadError && (
        <div
          role="alert"
          className="mb-4 flex items-center gap-2 rounded-lg border border-warning-600/20 bg-warning-600/10 px-3 py-2 text-sm text-warning-200"
        >
          <XCircle className="h-4 w-4 shrink-0 text-warning-400" />
          <span>{downloadError}</span>
        </div>
      )}

      {status.status === "done" && summary && (
        <div className="mb-4 space-y-3 rounded-lg border border-green-500/20 bg-green-500/5 p-4">
          <div className="flex items-center gap-2 text-sm text-green-400">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>
              Export ready — {summary.game_count} games, {summary.review_count} reviews,{" "}
              {summary.note_count} notes, {summary.chat_session_count} chat threads (
              {formatBytes(summary.total_bytes)})
            </span>
          </div>

          <div className="flex flex-wrap gap-2">
            {summary.files.length === 1 ? (
              <Button
                size="sm"
                variant="outline"
                onClick={() => handleDownloadFile(summary.files[0].filename)}
                disabled={downloading}
                className="gap-1.5"
              >
                <Download className="h-3.5 w-3.5" />
                {downloading ? "Downloading..." : `Download ${summary.files[0].filename}`}
              </Button>
            ) : (
              <>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => handleDownloadFile()}
                  disabled={downloading}
                  className="gap-1.5"
                >
                  <Download className="h-3.5 w-3.5" />
                  {downloading ? "Downloading..." : `Download all ${summary.part_count} parts`}
                </Button>
                {summary.files.map((file) => (
                  <Button
                    key={file.filename}
                    size="sm"
                    variant="ghost"
                    onClick={() => handleDownloadFile(file.filename)}
                    disabled={downloading}
                    className="gap-1.5 text-xs"
                  >
                    <Download className="h-3 w-3" />
                    {file.filename} ({formatBytes(file.size_bytes)})
                  </Button>
                ))}
              </>
            )}
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          onClick={handleStart}
          disabled={starting || isRunning}
          className="gap-1.5"
        >
          {starting || isRunning ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Exporting...
            </>
          ) : status.status === "done" ? (
            <>
              <RefreshCw className="h-3.5 w-3.5" />
              Regenerate Export
            </>
          ) : (
            <>
              <Download className="h-3.5 w-3.5" />
              Export for NotebookLM
            </>
          )}
        </Button>
        <span className="text-xs text-text-muted">
          No API keys, OAuth tokens, emails, or platform account IDs are included.
        </span>
      </div>
    </Card>
  )
}
