import { useRef, useState, type FormEvent } from 'react'
import { accountRequest, type Account } from '../lib/accounts'
import { accountError, useUi } from '../lib/uiLanguage'

type Props = { onSession: (account: Account) => void; admin?: false; initialMode?: 'login' | 'register' }
  | { onSession: () => void; admin: true; initialMode?: never }

export function LoginPage(props: Props) {
  const { tr, locale } = useUi()
  const [registering, setRegistering] = useState(props.initialMode === 'register')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [sentEmail, setSentEmail] = useState('')
  const [busy, setBusy] = useState<'submit' | 'send' | null>(null)
  const [error, setError] = useState('')
  const emailInput = useRef<HTMLInputElement>(null)
  const isAdmin = props.admin === true
  const codeSent = registering && sentEmail !== '' && sentEmail === email

  async function sendCode() {
    if (busy || !emailInput.current?.reportValidity()) return
    setBusy('send')
    setError('')
    try {
      await accountRequest('/api/accounts/registration-code', 'POST', { email })
      setSentEmail(email)
      setCode('')
    } catch (err) {
      setError(accountError(err, tr))
    } finally {
      setBusy(null)
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || (registering && !codeSent)) return
    setBusy('submit')
    setError('')
    try {
      if (props.admin) {
        await accountRequest('/api/admin/login', 'POST', { email, password })
        props.onSession()
      } else {
        const account = registering
          ? await accountRequest<Account>('/api/accounts/register', 'POST', { email, name, password, code, locale })
          : await accountRequest<Account>('/api/accounts/login', 'POST', { email, password })
        props.onSession(account)
      }
      setPassword('')
      setCode('')
    } catch (err) {
      setError(accountError(err, tr))
    } finally {
      setBusy(null)
    }
  }

  const title = isAdmin ? tr('管理员登录', '管理員登入', 'Administrator sign-in')
    : registering ? tr('创建账号', '建立帳戶', 'Create an account')
      : tr('登录 Explore', '登入 Explore', 'Sign in to Explore')
  const feedback = error
    ? <p className="account-error" role="alert">{error}</p>
    : codeSent && <p className="account-note" role="status">{tr('验证码已发送，请查收邮件。', '驗證碼已發送，請查收電郵。', 'We sent a code to your email.')}</p>

  return (
    <main className="account-auth account-shell">
      <div className="account-login-card">
        {isAdmin ? <span className="account-brand">Explore</span> : <a className="account-brand" href="#/">Explore</a>}
        <h1>{title}</h1>
        <form className="account-form" onSubmit={submit}>
          <label>{tr('邮箱', '電郵', 'Email')}
            <input ref={emailInput} type="email" autoComplete="username" maxLength={254} required value={email} disabled={Boolean(busy)} onChange={event => {
              setEmail(event.target.value)
              setCode('')
              setError('')
            }} onKeyDown={event => {
              if (registering && !codeSent && event.key === 'Enter' && !event.nativeEvent.isComposing) {
                event.preventDefault()
                void sendCode()
              }
            }} />
          </label>
          {registering && <>
            <div className="account-code-row">
              <label>{tr('验证码', '驗證碼', 'Verification code')}
                <input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required value={code}
                  disabled={!codeSent || Boolean(busy)} onChange={event => setCode(event.target.value)} />
              </label>
              <button className="account-secondary account-code-button" type="button" disabled={Boolean(busy)} onClick={() => void sendCode()}>
                {busy === 'send' ? tr('发送中…', '發送中…', 'Sending…')
                  : codeSent ? tr('重新发送', '重新發送', 'Resend code') : tr('发送验证码', '發送驗證碼', 'Send code')}
              </button>
            </div>
            <label>{tr('名字', '名字', 'Name')}
              <input autoComplete="name" maxLength={40} required value={name} disabled={Boolean(busy)} onChange={event => setName(event.target.value)} />
            </label>
          </>}
          <label>{tr('密码', '密碼', 'Password')}
            <input type="password" autoComplete={registering ? 'new-password' : 'current-password'} minLength={registering ? 8 : 1}
              maxLength={128} required value={password} disabled={Boolean(busy)} onChange={event => setPassword(event.target.value)} />
          </label>
          {registering ? <div className="account-registration-feedback">{feedback}</div> : feedback}
          <button className="account-primary" type="submit" disabled={Boolean(busy) || (registering && !codeSent)}>
            {busy === 'submit' ? tr('处理中…', '處理中…', 'Working…')
              : registering ? tr('注册', '註冊', 'Register') : tr('登录', '登入', 'Sign in')}
          </button>
        </form>
        {!isAdmin && <div className="account-login-links">
          <button className="account-text" type="button" disabled={Boolean(busy)} onClick={() => {
            setRegistering(!registering)
            setPassword('')
            setCode('')
            setSentEmail('')
            setError('')
          }}>
            {registering ? tr('已有账号？登录', '已有帳戶？登入', 'Already registered? Sign in') : tr('创建账号', '建立帳戶', 'Create an account')}
          </button>
          <a href="#/chat">{tr('返回问答', '返回問答', 'Back to chat')}</a>
        </div>}
      </div>
    </main>
  )
}
