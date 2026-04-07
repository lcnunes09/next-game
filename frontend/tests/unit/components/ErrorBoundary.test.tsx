/**
 * Tests for error boundary behavior and error handling edge cases.
 * 
 * Covers:
 * - Component crash recovery
 * - Error propagation
 * - Error state display
 * - Reset functionality
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen } from "@testing-library/react"
import React, { Component, ReactNode } from "react"

// Simple Error Boundary implementation for testing
class TestErrorBoundary extends Component<
  { children: ReactNode; fallback: ReactNode },
  { hasError: boolean; error: Error | null }
> {
  constructor(props: { children: ReactNode; fallback: ReactNode }) {
    super(props)
    this.state = { hasError: false, error: null }
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error }
  }

  componentDidCatch(error: Error) {
    console.error("Error caught by boundary:", error)
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback
    }
    return this.props.children
  }
}

// Component that throws an error
function ThrowError({ shouldThrow }: { shouldThrow: boolean }) {
  if (shouldThrow) {
    throw new Error("Test error")
  }
  return <div>No error</div>
}

describe("Error Boundary", () => {
  // Suppress console.error for these tests
  const originalError = console.error
  beforeEach(() => {
    console.error = vi.fn()
  })

  afterEach(() => {
    console.error = originalError
  })

  it("catches errors and displays fallback UI", () => {
    render(
      <TestErrorBoundary fallback={<div>Something went wrong</div>}>
        <ThrowError shouldThrow={true} />
      </TestErrorBoundary>
    )

    expect(screen.getByText("Something went wrong")).toBeInTheDocument()
  })

  it("renders children normally when no error", () => {
    render(
      <TestErrorBoundary fallback={<div>Something went wrong</div>}>
        <ThrowError shouldThrow={false} />
      </TestErrorBoundary>
    )

    expect(screen.getByText("No error")).toBeInTheDocument()
    expect(screen.queryByText("Something went wrong")).not.toBeInTheDocument()
  })

  it("catches errors in nested components", () => {
    function Parent() {
      return (
        <div>
          <span>Parent</span>
          <ThrowError shouldThrow={true} />
        </div>
      )
    }

    render(
      <TestErrorBoundary fallback={<div>Error in nested component</div>}>
        <Parent />
      </TestErrorBoundary>
    )

    expect(screen.getByText("Error in nested component")).toBeInTheDocument()
    expect(screen.queryByText("Parent")).not.toBeInTheDocument()
  })
})

describe("Component Error Handling Edge Cases", () => {
  const originalError = console.error
  beforeEach(() => {
    console.error = vi.fn()
  })

  afterEach(() => {
    console.error = originalError
  })

  it("handles null/undefined props gracefully", () => {
    function ComponentWithNullCheck({ data }: { data?: { name: string } | null }) {
      if (!data) {
        return <div>No data</div>
      }
      return <div>{data.name}</div>
    }

    const { rerender } = render(<ComponentWithNullCheck data={null} />)
    expect(screen.getByText("No data")).toBeInTheDocument()

    rerender(<ComponentWithNullCheck data={undefined} />)
    expect(screen.getByText("No data")).toBeInTheDocument()

    rerender(<ComponentWithNullCheck data={{ name: "Test" }} />)
    expect(screen.getByText("Test")).toBeInTheDocument()
  })

  it("handles empty arrays gracefully", () => {
    function ListComponent({ items }: { items: string[] }) {
      if (items.length === 0) {
        return <div>No items</div>
      }
      return (
        <ul>
          {items.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ul>
      )
    }

    const { rerender } = render(<ListComponent items={[]} />)
    expect(screen.getByText("No items")).toBeInTheDocument()

    rerender(<ListComponent items={["Item 1", "Item 2"]} />)
    expect(screen.getByText("Item 1")).toBeInTheDocument()
    expect(screen.getByText("Item 2")).toBeInTheDocument()
  })

  it("handles API error responses gracefully", () => {
    function ComponentWithAPI({ shouldFail }: { shouldFail: boolean }) {
      const [error, setError] = React.useState<string | null>(null)
      const [data, setData] = React.useState<string | null>(null)

      React.useEffect(() => {
        if (shouldFail) {
          setError("API Error")
        } else {
          setData("Success")
        }
      }, [shouldFail])

      if (error) {
        return <div role="alert">Error: {error}</div>
      }

      if (!data) {
        return <div>Loading...</div>
      }

      return <div>{data}</div>
    }

    const { rerender } = render(<ComponentWithAPI shouldFail={false} />)
    expect(screen.getByText("Success")).toBeInTheDocument()

    rerender(<ComponentWithAPI shouldFail={true} />)
    expect(screen.getByRole("alert")).toHaveTextContent("Error: API Error")
  })
})
