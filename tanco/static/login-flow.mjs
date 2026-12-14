// Control flow of the login page. This module has no imports and does not
// touch the DOM, so it also runs in node (see tests/login_flow_test.mjs).
//
// The rule: a failure in the sign-in code must not stop the page setup.
// The user must always get a message and a way to try again.

function errorText(prefix, error) {
  const detail = (error && (error.code || error.message)) || String(error)
  return `${prefix}: ${detail}` }

// Load the sign-in module (login.mjs). It imports the Firebase SDK from a CDN
// and waits for the auth state, so the load can fail. Returns null on failure.
async function loadAuth(importAuth, ui) {
  try { return await importAuth() }
  catch (error) {
    console.error(error)
    ui.showError(errorText('Could not load the sign-in code', error)
      + '. Reload the page to try again.')
    return null }}

// Run on each load of the login page.
// Returns 'success', 'buttons' or 'unavailable'.
async function startLoginPage(auth, ui) {
  if (!auth) { return 'unavailable' }
  // After signInWithRedirect comes back from the provider, this completes the
  // login. It rejects when the provider returns an authentication error.
  try { await auth.processRedirectResult() }
  catch (error) {
    console.error(error)
    ui.showError(errorText('Login failed', error) + '. Try again.') }
  if (auth.currentUser()) { ui.onLoginSuccess(); return 'success' }
  ui.showButtons()
  return 'buttons' }

// Run when the user clicks a login button.
async function tryLogin(auth, how, ui) {
  if (!auth) {
    ui.showError('The sign-in code is not loaded. Reload the page to try again.')
    return false }
  ui.clearError()
  try { await auth.attemptLogin(how); return true }
  catch (error) {
    console.error(error)
    ui.showError(errorText('Login failed', error) + '. Try again.')
    return false }}

export { errorText, loadAuth, startLoginPage, tryLogin };
