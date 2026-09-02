import { redirect } from "next/navigation"

/**
 * Legacy route — game detail lives in the library modal now. A server
 * redirect, not a client `router.replace` in an effect: the previous
 * version rendered a blank frame (no NavBar, no content) before the
 * client-side redirect ran.
 */
export default function GameDetailPage() {
  redirect("/library")
}
