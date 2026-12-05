import { useState, type FormEvent } from 'react'
import { AccountAvatar, AvatarControl, LocaleSelect } from '../components/AccountFields'
import { accountRequest, uploadAvatar, type Account } from '../lib/accounts'
import { accountError, useUi } from '../lib/uiLanguage'

const ME = '/api/accounts/me'
type Section = 'profile' | 'deepseek' | 'preferences'

export function SettingsPage({ account, section, onChange }: {
  account: Account; section: Section; onChange: (value: Account) => void
}) {
  const { tr } = useUi()
  const [name, setName] = useState(account.name)
  const [locale, setLocale] = useState(account.locale)
  const [key, setKey] = useState('')
  const [pending, setPending] = useState(false)
  const [feedback, setFeedback] = useState<{ section: Section; error?: string } | null>(null)
  const languageLabel = tr('界面语言', '介面語言', 'Interface language')
  const labels = {
    profile: tr('个人资料', '個人資料', 'Profile'),
    deepseek: tr('密钥', '密鑰', 'API key'),
    preferences: tr('偏好', '偏好', 'Preferences'),
  }
  const categories: Section[] = ['profile', 'deepseek', 'preferences']

  async function update(section: Section, action: () => Promise<Account>) {
    setPending(true)
    setFeedback(null)
    try {
      onChange(await action())
      setFeedback({ section })
    } catch (error) {
      setFeedback({ section, error: accountError(error, tr) })
    } finally {
      setPending(false)
    }
  }

  function saveName(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void update('profile', async () => {
      const updated = await accountRequest<Account>(ME, 'PATCH', { name, locale: account.locale })
      setName(updated.name)
      return updated
    })
  }

  function saveLanguage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void update('preferences', () => accountRequest<Account>(ME, 'PATCH', { name: account.name, locale }))
  }

  function saveKey(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void update('deepseek', async () => {
      const updated = await accountRequest<Account>(`${ME}/deepseek-key`, 'PUT', { key })
      setKey('')
      return updated
    })
  }

  function feedbackFor(section: Section) {
    if (feedback?.section !== section) return null
    return feedback.error
      ? <p className="account-feedback account-error" role="alert">{feedback.error}</p>
      : <p className="account-feedback" role="status">{tr('已保存', '已儲存', 'Saved')}</p>
  }

  return (
    <div className="account-shell account-settings-shell">
      <aside className="account-settings-sidebar" aria-labelledby="settings-title">
        <a className="account-back" href="#/chat">← {tr('返回问答', '返回問答', 'Back to chat')}</a>
        <h1 id="settings-title">{tr('设置', '設定', 'Settings')}</h1>
        <nav className="account-settings-nav" aria-label={tr('设置分类', '設定分類', 'Settings categories')}>
          {categories.map(category => (
            <a key={category} href={category === 'profile' ? '#/settings' : `#/settings?section=${category}`}
              aria-current={section === category ? 'page' : undefined}>
              {labels[category]}
            </a>
          ))}
        </nav>
      </aside>

      <main className="account-settings-main">
        <div className="account-settings-content">
          {section === 'profile' && <section aria-labelledby="settings-profile" className="account-settings-section account-settings-profile">
            <div className="account-identity">
              <AccountAvatar account={account} size="large" />
              <h2 id="settings-profile">{account.name}</h2>
              <p>{account.email}</p>
              <AvatarControl account={account} disabled={pending} showPreview={false} onChange={file => void update('profile', () => (
                file ? uploadAvatar(`${ME}/avatar`, file) : accountRequest<Account>(`${ME}/avatar`, 'DELETE')
              ))} />
            </div>
            <form className="account-compact-form account-settings-card" onSubmit={saveName}>
              <label className="account-compact-row" htmlFor="profile-name">{tr('名字', '名字', 'Name')}
                <input id="profile-name" value={name} autoComplete="name" required maxLength={40} disabled={pending}
                  onChange={event => setName(event.target.value)} />
              </label>
              <div className="account-actions">
                {feedbackFor('profile')}
                <button type="submit" className="account-primary" disabled={pending || name.trim() === account.name}>
                  {tr('保存', '儲存', 'Save')}
                </button>
              </div>
            </form>
          </section>}

          {section === 'preferences' && <section aria-labelledby="settings-language" className="account-settings-section">
            <h2 id="settings-language">{labels.preferences}</h2>
            <form className="account-compact-form account-settings-card" onSubmit={saveLanguage}>
              <div className="account-compact-row">
                <span>{languageLabel}</span>
                <LocaleSelect value={locale} onChange={setLocale} label={languageLabel} disabled={pending} />
              </div>
              <div className="account-actions">
                {feedbackFor('preferences')}
                <button type="submit" className="account-primary" disabled={pending || locale === account.locale}>
                  {tr('保存语言', '儲存語言', 'Save language')}
                </button>
              </div>
            </form>
          </section>}

          {section === 'deepseek' && <section aria-labelledby="settings-deepseek" className="account-settings-section">
            <h2 id="settings-deepseek">DeepSeek API Key</h2>
            <form className="account-compact-form account-settings-card" onSubmit={saveKey}>
              <p className="account-note">{account.has_api_key ? tr('已配置', '已設定', 'Configured') : tr('未配置', '未設定', 'Not configured')}</p>
              <label className="account-compact-row" htmlFor="deepseek-key">
                {account.has_api_key ? tr('新密钥', '新密鑰', 'New key') : tr('密钥', '密鑰', 'Key')}
                <input id="deepseek-key" type="password" autoComplete="off" spellCheck={false}
                  minLength={8} maxLength={512} required value={key} disabled={pending} onChange={event => setKey(event.target.value)} />
              </label>
              <div className="account-actions">
                {feedbackFor('deepseek')}
                {account.has_api_key && <button type="button" className="account-secondary" disabled={pending}
                  onClick={() => void update('deepseek', () => accountRequest<Account>(`${ME}/deepseek-key`, 'DELETE'))}>
                  {tr('清除密钥', '清除密鑰', 'Remove key')}
                </button>}
                <button type="submit" className="account-primary" disabled={pending || !key.trim()}>
                  {tr('保存密钥', '儲存密鑰', 'Save key')}
                </button>
              </div>
            </form>
          </section>}
        </div>
      </main>
    </div>
  )
}
