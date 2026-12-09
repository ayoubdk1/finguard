import { useState, type FormEvent } from 'react'
import { onboardComplianceCustomer, screenComplianceName, verifyCustomerKyc } from '../../services/api'

export function KycPage() {
  const [userId, setUserId] = useState('')
  const [legalName, setLegalName] = useState('')
  const [dob, setDob] = useState('1990-01-01')
  const [nationality, setNationality] = useState('TN')
  const [nationalId, setNationalId] = useState('')
  const [customerId, setCustomerId] = useState('')
  const [kycTier, setKycTier] = useState('TIER_2')
  const [docType, setDocType] = useState('PASSPORT')
  const [storageRef, setStorageRef] = useState('')
  const [sha256, setSha256] = useState('')
  const [screenName, setScreenName] = useState('')
  const [resultMsg, setResultMsg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function handleOnboard(e: FormEvent) {
    e.preventDefault()
    setError(null)
    try {
      const res = await onboardComplianceCustomer({
        user_id: userId.trim(),
        legal_name: legalName.trim(),
        dob,
        nationality: nationality.trim().toUpperCase(),
        national_id: nationalId.trim(),
      })
      setCustomerId(res.customer_id)
      setResultMsg(`Customer ${res.customer_id} onboarded (${res.kyc_status})`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Onboarding failed')
    }
  }

  async function handleVerify(e: FormEvent) {
    e.preventDefault()
    setError(null)
    try {
      const res = await verifyCustomerKyc(customerId.trim(), {
        kyc_tier: kycTier,
        doc_type: docType,
        storage_ref: storageRef.trim(),
        sha256: sha256.trim(),
      })
      setResultMsg(`KYC verified for ${res.customer_id}: ${res.kyc_status} (${res.kyc_tier})`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'KYC verification failed')
    }
  }

  async function handleScreen(e: FormEvent) {
    e.preventDefault()
    setError(null)
    try {
      const res = await screenComplianceName(screenName.trim())
      setResultMsg(`Screening result: ${JSON.stringify(res)}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Screening failed')
    }
  }

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <h2>KYC &amp; Compliance</h2>
          <p>Customer onboarding, document verification, and watchlist screening.</p>
        </div>
      </div>

      {error && <div className="auth-error" role="alert">{error}</div>}
      {resultMsg && <div className="info-banner" role="status">{resultMsg}</div>}

      <div style={{ display: 'grid', gap: '16px', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))' }}>
        <form onSubmit={handleOnboard} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <h3>Onboard Customer</h3>
          <input value={userId} onChange={(e) => setUserId(e.target.value)} placeholder="User UUID" required />
          <input value={legalName} onChange={(e) => setLegalName(e.target.value)} placeholder="Legal Full Name" required />
          <input type="date" value={dob} onChange={(e) => setDob(e.target.value)} required />
          <input value={nationality} onChange={(e) => setNationality(e.target.value)} placeholder="Nationality (TN)" required />
          <input value={nationalId} onChange={(e) => setNationalId(e.target.value)} placeholder="National ID" required />
          <button type="submit" className="primary-button">Onboard</button>
        </form>

        <form onSubmit={handleVerify} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <h3>Verify KYC</h3>
          <input value={customerId} onChange={(e) => setCustomerId(e.target.value)} placeholder="Customer UUID" required />
          <select value={kycTier} onChange={(e) => setKycTier(e.target.value)}>
            <option value="TIER_1">TIER_1</option>
            <option value="TIER_2">TIER_2</option>
            <option value="TIER_3">TIER_3</option>
          </select>
          <input value={docType} onChange={(e) => setDocType(e.target.value)} placeholder="PASSPORT" required />
          <input value={storageRef} onChange={(e) => setStorageRef(e.target.value)} placeholder="s3://kyc/doc.pdf" required />
          <input value={sha256} onChange={(e) => setSha256(e.target.value)} placeholder="64-char SHA-256" required />
          <button type="submit" className="primary-button">Verify KYC</button>
        </form>

        <form onSubmit={handleScreen} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <h3>Watchlist Screening</h3>
          <input value={screenName} onChange={(e) => setScreenName(e.target.value)} placeholder="Full name to screen" required />
          <button type="submit" className="secondary-button">Screen Name</button>
        </form>
      </div>
    </section>
  )
}