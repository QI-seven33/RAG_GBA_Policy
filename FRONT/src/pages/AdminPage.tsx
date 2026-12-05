import { useEffect, useState, type FormEvent } from 'react'
import { AvatarControl, LocaleSelect } from '../components/AccountFields'
import { AccountError, accountRequest, LOCALES, uploadAvatar, type Account } from '../lib/accounts'
import { accountError, useUi } from '../lib/uiLanguage'
import { LoginPage } from './LoginPage'

const USERS = '/api/admin/users'
const userPath = (id: string) => `${USERS}/${encodeURIComponent(id)}`

export function AdminPage() {
  const { tr, locale } = useUi()
  const [users, setUsers] = useState<Account[] | null>(null)
  const [signedOut, setSignedOut] = useState(false)
  const [current, setCurrent] = useState<Account | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  function reportError(err: unknown) {
    if (err instanceof AccountError && err.status === 401) {
      setCurrent(null)
      setUsers(null)
      setSignedOut(true)
    } else {
      setError(accountError(err, tr))
    }
  }

  async function loadUsers() {
    setError('')
    try {
      setUsers(await accountRequest<Account[]>(USERS))
      setSignedOut(false)
    } catch (err) {
      reportError(err)
    }
  }

  useEffect(() => { void loadUsers() }, [])

  async function openUser(id: string) {
    setPending(true)
    setError('')
    try {
      setCurrent(await accountRequest<Account>(userPath(id)))
    } catch (err) {
      reportError(err)
    } finally {
      setPending(false)
    }
  }

  function onUpdated(profile: Account) {
    setUsers(items => items?.map(item => item.id === profile.id ? profile : item) ?? null)
    setCurrent(profile)
  }

  async function logout() {
    setPending(true)
    setError('')
    try {
      await accountRequest('/api/admin/logout', 'POST')
      setUsers(null)
      setCurrent(null)
      setSignedOut(true)
    } catch (err) {
      reportError(err)
    } finally {
      setPending(false)
    }
  }

  if (signedOut) return <LoginPage admin onSession={() => void loadUsers()} />
  if (users === null) return <main className="account-auth account-shell" aria-busy={!error}>
    {error ? <div className="account-form"><p role="alert">{error}</p><button className="account-primary" onClick={() => void loadUsers()}>{tr('重试', '重試', 'Retry')}</button></div>
      : <p role="status">{tr('正在加载…', '正在載入…', 'Loading…')}</p>}
  </main>

  return (
    <div className="account-shell">
      <header className="account-top">
        <span className="account-brand">Explore</span>
        <button className="account-text" type="button" disabled={pending} onClick={() => void logout()}>{tr('退出登录', '登出', 'Sign out')}</button>
      </header>
      <main className="account-main account-main--wide">
        <h1>{tr('用户管理', '使用者管理', 'Manage users')}</h1>
        {error && <p className="account-error" role="alert">{error}</p>}
        {current ? <AdminUserForm key={current.id} account={current} onUpdated={onUpdated} onClose={() => setCurrent(null)} onError={reportError}
          onDeleted={id => { setUsers(items => items?.filter(item => item.id !== id) ?? null); setCurrent(null) }} />
          : <section className="account-panel account-table" aria-label={tr('用户列表', '使用者清單', 'User list')}>
            {users.length ? <table>
              <thead><tr>
                <th>{tr('名字', '名字', 'Name')}</th><th>{tr('邮箱', '電郵', 'Email')}</th><th>{tr('语言', '語言', 'Language')}</th>
                <th>DeepSeek API Key</th><th>{tr('注册日期', '註冊日期', 'Registered')}</th><th>{tr('操作', '操作', 'Action')}</th>
              </tr></thead>
              <tbody>{users.map(user => <tr key={user.id}>
                <td>{user.name} {user.is_original && <OriginalAccountBadge />}</td><td>{user.email}</td><td>{LOCALES[user.locale]}</td>
                <td>{user.has_api_key ? tr('已配置', '已設定', 'Configured') : tr('未配置', '未設定', 'Not configured')}</td>
                <td>{new Date(user.created_at).toLocaleDateString(locale)}</td>
                <td><button className="account-text" type="button" disabled={pending} onClick={() => void openUser(user.id)}
                  aria-label={`${tr('编辑', '編輯', 'Edit')} ${user.email}`}>{tr('编辑', '編輯', 'Edit')}</button></td>
              </tr>)}</tbody>
            </table> : <p>{tr('暂无用户。', '暫無使用者。', 'No users yet.')}</p>}
          </section>}
      </main>
    </div>
  )
}

function OriginalAccountBadge() {
  const { tr } = useUi()
  return <span className="account-original-badge">
    {tr('原始用户 · 不可删除', '原始使用者 · 不可刪除', 'Original account · Protected')}
  </span>
}

function AdminUserForm({ account, onUpdated, onDeleted, onClose, onError }: {
  account: Account; onUpdated: (profile: Account) => void; onDeleted: (id: string) => void;
  onClose: () => void; onError: (error: unknown) => void
}) {
  const { tr } = useUi()
  const [name, setName] = useState(account.name)
  const [email, setEmail] = useState(account.email)
  const [locale, setLocale] = useState(account.locale)
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState(false)
  const [saved, setSaved] = useState(false)
  const path = userPath(account.id)

  async function perform(action: () => Promise<void>) {
    setPending(true)
    setSaved(false)
    try {
      await action()
      setSaved(true)
    } catch (err) {
      onError(err)
    } finally {
      setPending(false)
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void perform(async () => {
      const profile = await accountRequest<Account>(path, 'PATCH', { name, email, locale, password: password || null })
      setName(profile.name)
      setEmail(profile.email)
      setPassword('')
      onUpdated(profile)
    })
  }

  function removeUser() {
    if (!window.confirm(tr(`删除 ${account.email} 的账号？`, `刪除 ${account.email} 的帳戶？`, `Delete the account for ${account.email}?`))) return
    void perform(async () => {
      await accountRequest(path, 'DELETE')
      onDeleted(account.id)
    })
  }

  return (
    <section className="account-panel account-admin-detail">
      <button className="account-text account-start" type="button" onClick={onClose} disabled={pending}>← {tr('返回用户列表', '返回使用者清單', 'Back to users')}</button>
      <h2>{account.name} {account.is_original && <OriginalAccountBadge />}</h2>
      <div className="account-setting-row">
        <span>{tr('头像', '頭像', 'Avatar')}</span>
        <AvatarControl account={account} disabled={pending} onChange={file => void perform(async () => {
          onUpdated(file ? await uploadAvatar(`${path}/avatar`, file) : await accountRequest<Account>(`${path}/avatar`, 'DELETE'))
        })} />
      </div>
      <form className="account-form" onSubmit={save}>
        <label className="account-setting-row">{tr('名字', '名字', 'Name')}
          <input required value={name} maxLength={40} onChange={event => setName(event.target.value)} />
        </label>
        <label className="account-setting-row">{tr('邮箱', '電郵', 'Email')}
          <input required type="email" value={email} maxLength={254} onChange={event => setEmail(event.target.value)} />
        </label>
        <div className="account-setting-row"><span>{tr('界面语言', '介面語言', 'Interface language')}</span>
          <LocaleSelect value={locale} onChange={setLocale} label={tr('界面语言', '介面語言', 'Interface language')} disabled={pending} />
        </div>
        <label className="account-setting-row">{tr('重置密码', '重設密碼', 'Reset password')}
          <input type="password" autoComplete="new-password" value={password} minLength={8} maxLength={128}
            placeholder={tr('留空则保留现有密码', '留空則保留現有密碼', 'Leave blank to keep the password')} onChange={event => setPassword(event.target.value)} />
        </label>
        <div className="account-actions"><button className="account-primary" type="submit" disabled={pending}>{tr('保存资料', '儲存資料', 'Save profile')}</button></div>
      </form>
      <div className="account-setting-row">
        <span>DeepSeek API Key</span>
        {account.has_api_key ? <button type="button" className="account-secondary" disabled={pending} onClick={() => void perform(async () => {
          onUpdated(await accountRequest<Account>(`${path}/deepseek-key`, 'DELETE'))
        })}>{tr('清除已配置密钥', '清除已設定密鑰', 'Remove configured key')}</button>
          : <span className="account-value">{tr('未配置', '未設定', 'Not configured')}</span>}
      </div>
      {!account.is_original && <div className="account-actions"><button className="account-danger" type="button" disabled={pending} onClick={removeUser}>{tr('删除账号', '刪除帳戶', 'Delete account')}</button></div>}
      {saved && <p className="account-note" role="status">{tr('资料已更新。', '資料已更新。', 'Account updated.')}</p>}
    </section>
  )
}
