"use client"

import { useEffect } from "react"
import { useRouter } from "next/navigation"

export default function GameDetailPage() {
  const router = useRouter()

  useEffect(() => {
    router.replace("/library")
  }, [router])

  return null
}
