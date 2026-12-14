import { ClerkProvider, SignInButton, UserButton, useAuth } from '@clerk/react'
import { useEffect, useRef } from 'react'
import { authMode } from './api'
import { Session } from './main'

function Account() {
  const { isLoaded, isSignedIn, userId, getToken } = useAuth()
  const identityKey = isLoaded ? (isSignedIn ? (userId ?? 'signed-in') : 'guest') : ''
  const previousIdentity = useRef('')
  // Reset location hash only on explicit identity switches so reload-on-pause keeps its run URL.
  useEffect(() => {
    if (!identityKey) return
    if (previousIdentity.current && previousIdentity.current !== identityKey) {
      location.hash = ''
    }
    previousIdentity.current = identityKey
  }, [identityKey])
  if (!isLoaded)
    return (
      <p className="center" role="status">
        Checking your session…
      </p>
    )
  if (!isSignedIn && authMode === 'clerk')
    return (
      <div className="center">
        <SignInButton mode="modal">
          <button type="button" className="primary">
            Sign in to TalentScope
          </button>
        </SignInButton>
      </div>
    )
  return isSignedIn ? (
    <Session
      key={userId}
      getToken={getToken}
      profile={
        <>
          <UserButton />
          My workspace
        </>
      }
    />
  ) : (
    <Session
      key="guest"
      profile={
        <SignInButton mode="modal">
          <button type="button" className="outline-btn">
            Sign in
          </button>
        </SignInButton>
      }
    />
  )
}
export default function Authenticated() {
  const key = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY
  if (!key || !['clerk', 'both'].includes(authMode))
    return (
      <p role="alert" className="center">
        Sign-in is not configured.
      </p>
    )
  return (
    <ClerkProvider publishableKey={key}>
      <Account />
    </ClerkProvider>
  )
}
