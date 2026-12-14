// Tests for tanco/static/login-flow.mjs. Run with: node tests/login_flow_test.mjs
// tests/test_login_flow.py runs this file as part of the unit tests.
import assert from 'node:assert/strict'
import { loadAuth, startLoginPage, tryLogin } from '../tanco/static/login-flow.mjs'

function fakeUi() {
  const ui = { calls: [], error: null }
  ui.showButtons = () => { ui.calls.push('buttons') }
  ui.showError = (text) => { ui.calls.push('error'); ui.error = text }
  ui.clearError = () => { ui.calls.push('clear'); ui.error = null }
  ui.onLoginSuccess = () => { ui.calls.push('success') }
  return ui }

function fakeAuth({ user = null, redirect = async () => null, login = async () => {} } = {}) {
  return {
    currentUser: () => user,
    processRedirectResult: redirect,
    attemptLogin: login }}

const authError = () => Object.assign(new Error('boom'), { code: 'auth/access-denied' })
const tests = {}

// --- page load ---

tests['no redirect result and no user: show the buttons'] = async () => {
  const ui = fakeUi()
  assert.equal(await startLoginPage(fakeAuth(), ui), 'buttons')
  assert.deepEqual(ui.calls, ['buttons']) }

tests['signed-in user: submit the success form, no buttons'] = async () => {
  const ui = fakeUi()
  assert.equal(await startLoginPage(fakeAuth({ user: { accessToken: 't' } }), ui), 'success')
  assert.deepEqual(ui.calls, ['success']) }

tests['redirect result is read before the user check'] = async () => {
  const ui = fakeUi()
  let user = null
  const auth = fakeAuth({ redirect: async () => { user = { accessToken: 't' } } })
  auth.currentUser = () => user
  assert.equal(await startLoginPage(auth, ui), 'success') }

// The Codex finding: getRedirectResult rejects on a provider error.
tests['redirect error: show the error AND the buttons'] = async () => {
  const ui = fakeUi()
  const auth = fakeAuth({ redirect: async () => { throw authError() } })
  assert.equal(await startLoginPage(auth, ui), 'buttons')
  assert.deepEqual(ui.calls, ['error', 'buttons'])
  assert.match(ui.error, /Login failed: auth\/access-denied/) }

tests['redirect error with a user already signed in: still succeed'] = async () => {
  const ui = fakeUi()
  const auth = fakeAuth({ user: { accessToken: 't' }, redirect: async () => { throw authError() } })
  assert.equal(await startLoginPage(auth, ui), 'success')
  assert.deepEqual(ui.calls, ['error', 'success']) }

tests['redirect error that is not an Error object'] = async () => {
  const ui = fakeUi()
  const auth = fakeAuth({ redirect: async () => { throw 'plain text' } })
  assert.equal(await startLoginPage(auth, ui), 'buttons')
  assert.match(ui.error, /Login failed: plain text/) }

// --- load of the sign-in module ---

tests['sign-in module loads: return it, no error'] = async () => {
  const ui = fakeUi()
  const auth = fakeAuth()
  assert.equal(await loadAuth(async () => auth, ui), auth)
  assert.deepEqual(ui.calls, []) }

tests['sign-in module fails to load: show an error, page start does not throw'] = async () => {
  const ui = fakeUi()
  const auth = await loadAuth(async () => { throw new TypeError('Failed to fetch module') }, ui)
  assert.equal(auth, null)
  assert.match(ui.error, /Could not load the sign-in code: Failed to fetch module/)
  assert.equal(await startLoginPage(auth, ui), 'unavailable')
  assert.deepEqual(ui.calls, ['error']) }

// --- click on a login button ---

tests['click: start the login and clear an old error'] = async () => {
  const ui = fakeUi()
  const seen = []
  const auth = fakeAuth({ login: async (how) => { seen.push(how) } })
  assert.equal(await tryLogin(auth, 'google', ui), true)
  assert.deepEqual(seen, ['google'])
  assert.deepEqual(ui.calls, ['clear']) }

tests['click: login start rejects: show the error, do not throw'] = async () => {
  const ui = fakeUi()
  const auth = fakeAuth({ login: async () => { throw authError() } })
  assert.equal(await tryLogin(auth, 'google', ui), false)
  assert.match(ui.error, /Login failed: auth\/access-denied/) }

tests['click when the sign-in module did not load: show an error'] = async () => {
  const ui = fakeUi()
  assert.equal(await tryLogin(null, 'google', ui), false)
  assert.match(ui.error, /not loaded/) }

// --- runner ---

const realError = console.error
console.error = () => {}  // the code under test logs each error it handles
let failed = 0
for (const [name, fn] of Object.entries(tests)) {
  try { await fn(); console.log(`ok   ${name}`) }
  catch (error) { failed += 1; console.log(`FAIL ${name}\n${error.stack}`) }}
console.error = realError
console.log(`${Object.keys(tests).length - failed} of ${Object.keys(tests).length} passed`)
process.exit(failed ? 1 : 0)
