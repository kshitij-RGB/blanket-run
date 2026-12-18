import { Amplify } from 'aws-amplify'
import { fetchAuthSession, signIn, signOut } from 'aws-amplify/auth'

Amplify.configure({
  Auth: {
    Cognito: {
      userPoolId: import.meta.env.VITE_USER_POOL_ID,
      userPoolClientId: import.meta.env.VITE_USER_POOL_CLIENT_ID,
      loginWith: { username: true },
    },
  },
})

function userFromToken(token) {
  const p = token.payload
  const groups = p['cognito:groups'] || []
  return {
    sub: p.sub,
    username: p['cognito:username'],
    name: p.name || p['cognito:username'],
    groups,
    isCoordinator: groups.includes('coordinators'),
  }
}

export async function currentUser() {
  try {
    const { tokens } = await fetchAuthSession()
    return tokens?.idToken ? userFromToken(tokens.idToken) : null
  } catch {
    return null
  }
}

export async function idToken() {
  const { tokens } = await fetchAuthSession()
  return tokens?.idToken?.toString()
}

export async function login(username, password) {
  await signOut().catch(() => {})
  const result = await signIn({ username: username.trim(), password, options: { authFlowType: 'USER_SRP_AUTH' } })
  if (!result.isSignedIn) throw new Error(`Sign-in needs another step: ${result.nextStep?.signInStep}`)
  return currentUser()
}

export const logout = () => signOut()
