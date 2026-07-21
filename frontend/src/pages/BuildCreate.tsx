import { useState, useEffect } from 'react'
import axios from 'axios'

interface SteamGame {
  app_id: string
  title: string
  platforms: {
    windows: boolean
    mac: boolean
    linux: boolean
  }
  release_date: string
  header_image: string
}

interface SelectedGame {
  app_id: string
  title: string
  release_date?: string
  header_image?: string
}

export default function BuildCreate() {
  const [budget, setBudget] = useState('')
  const [gameQuery, setGameQuery] = useState('')
  const [searchResults, setSearchResults] = useState<SteamGame[]>([])
  const [selectedGames, setSelectedGames] = useState<SelectedGame[]>([])
  const [searchLoading, setSearchLoading] = useState(false)
  const [submitLoading, setSubmitLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [result, setResult] = useState<any | null>(null)
  const [showDropdown, setShowDropdown] = useState(false)
  const [diagnostics, setDiagnostics] = useState<any[]>([])
  
  const [location, setLocation] = useState('any')
  const [rgb, setRgb] = useState('any')
  const [cooling, setCooling] = useState('air')

  const [negotiateLoading, setNegotiateLoading] = useState(false)
  const [upgradeLoading, setUpgradeLoading] = useState(false)
  const [monitorHz, setMonitorHz] = useState('144')

  const [revertLoading, setRevertLoading] = useState(false)
  const [finalizeLoading, setFinalizeLoading] = useState(false)

  const API_BASE = '/api/v1'

  const proxyImage = (url: string): string => {
    if (!url) return ''
  const encoded = btoa(unescape(encodeURIComponent(url)))
    return `${API_BASE}/images/proxy/${encoded}`
}

  // 게임 검색 (debounce)
  useEffect(() => {
    if (!gameQuery.trim()) {
      setSearchResults([])
      return
    }

    const timer = setTimeout(async () => {
      setSearchLoading(true)
      try {
        const response = await axios.get(`${API_BASE}/games/search`, {
          params: { q: gameQuery }
        })
        console.log('API 응답:', response.data)

        if (response.data.success && response.data.data) {
          const dbGames = response.data.data.results || []
          const steamGames = response.data.data.steam_results || []
          
          const combinedResults = [
            ...dbGames.map((g: any) => ({
              app_id: g.steam_app_id,
              title: g.title,
              platforms: { windows: true, mac: false, linux: false },
              release_date: g.release_date || 'DB 등록',
              header_image: g.header_image || ''
            })),
            ...steamGames
          ]
          console.log('검색 결과:', combinedResults)
          setSearchResults(combinedResults)
        }
      } catch (err: any) {
        console.error('게임 검색 실패:', err)
        setSearchResults([])
      } finally {
        setSearchLoading(false)
      }
    }, 300)

    return () => clearTimeout(timer)
  }, [gameQuery])

  const handleAddGame = (game: SteamGame) => {
    if (!selectedGames.find(g => g.app_id === game.app_id)) {
      setSelectedGames([...selectedGames, { 
        app_id: game.app_id, 
        title: game.title,
        release_date: game.release_date,
        header_image: game.header_image
      }])
      setGameQuery('')
      setSearchResults([])
      setShowDropdown(false)
    }
  }

  const handleRemoveGame = (appId: string) => {
    setSelectedGames(selectedGames.filter(g => g.app_id !== appId))
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    
    if (!budget || selectedGames.length === 0) {
      setError('예산과 게임을 선택해주세요.')
      return
    }

    setSubmitLoading(true)
    setError(null)
    setSuccess(null)
    setResult(null)

    try {
      // 옵션 값 변환 (프론트엔드 영어 → 백엔드 한국어)
      const placementMap: Record<string, string> = {
        'desk_top': '책상 위',
        'desk_under': '책상 아래',
        'mini_pc': '미니 PC',
        'any': '상관없음'
      }
      
      const rgbMap: Record<string, string> = {
        'flashy': '화려',
        'none': '없음',
        'any': '보통'
      }
      
      const coolingMap: Record<string, string> = {
        'water': '수랭',
        'air': '공랭'
      }

      const gameDataMap = Object.fromEntries(
        selectedGames.map(g => [g.app_id, {
          steam_app_id: g.app_id,
          title: g.title
        }])
      )
      
      const response = await axios.post(`${API_BASE}/builds/`, {
        budget_krw: parseInt(budget),
        game_ids: selectedGames.map(g => parseInt(g.app_id)),
        game_data: gameDataMap,
        placement_option: placementMap[location] || '상관없음',
        rgb_option: rgbMap[rgb] || '보통',
        cooling_option: coolingMap[cooling] || '공랭'
      })

      if (response.data.success) {
        const data = response.data.data
        if (data.status === 'no_matching_product') {
          setDiagnostics(data.diagnostics || [])
          setResult(null)
          setError('조건에 맞는 부품 조합을 찾지 못했습니다. 아래에서 어느 조건 때문인지 확인해보세요.')
        } else {
          setDiagnostics([])
          setResult(data)
          setSuccess('견적이 성공적으로 생성되었습니다!')
        }
      } else {
        setError(response.data.error || '견적 생성 실패')
      }
    } catch (err: any) {
      console.error('견적 생성 오류:', err)
      const errorMessage = err.response?.data?.error?.message || err.response?.data?.message || err.response?.data?.error || '견적 생성 중 오류가 발생했습니다'
      setError(typeof errorMessage === 'string' ? errorMessage : '견적 생성 중 오류가 발생했습니다')
    } finally {
      setSubmitLoading(false)
    }
  }
  const handleNegotiate = async () => {
  if (!result?.build_session_id) return
  setNegotiateLoading(true)
  setError(null)
  try {
    const response = await axios.post(
      `${API_BASE}/builds/${result.build_session_id}/branch-a/negotiate/`
    )
    if (response.data.success) {
      setResult(response.data.data)
      setSuccess('예산에 맞춰 부품을 조정했습니다.')
    } else {
      setError(response.data.error || '타협 처리 실패')
    }
  } catch (err: any) {
    setError(err.response?.data?.error?.message || '타협 처리 중 오류가 발생했습니다')
  } finally {
    setNegotiateLoading(false)
  }
}

const handleUpgrade = async (type: 'frame' | 'ram' | 'storage') => {
  if (!result?.build_session_id) return
  setUpgradeLoading(true)
  setError(null)
  try {
    const endpoint = type === 'frame' ? 'frame' : 'capacity'
    const body = type === 'frame' ? { monitor_refresh_rate_hz: parseInt(monitorHz) } : { target: type }
    const response = await axios.post(
      `${API_BASE}/builds/${result.build_session_id}/branch-b/${endpoint}/`,
      body
    )
    if (response.data.success) {
      setResult(response.data.data)
      setSuccess('업그레이드를 적용했습니다.')
    } else {
      setError(response.data.error?.message || response.data.error || '업그레이드 처리 실패')
    }
  } catch (err: any) {
    const errObj = err.response?.data?.error
    const msg = typeof errObj === 'string' ? errObj : errObj?.message
    setError(msg || '업그레이드 처리 중 오류가 발생했습니다')
  } finally {
    setUpgradeLoading(false)
  }
}

const handleRevert = async () => {
  if (!result?.build_session_id) return
  setRevertLoading(true)
  setError(null)
  try {
    const response = await axios.post(`${API_BASE}/builds/${result.build_session_id}/revert/`)
    if (response.data.success) {
      setResult(response.data.data)
      setSuccess('이전 견적으로 되돌렸습니다.')
    } else {
      const err = response.data.error
      setError(typeof err === 'string' ? err : err?.message || '되돌리기 실패')
    }
  } catch (err: any) {
    const errObj = err.response?.data?.error
    const msg = typeof errObj === 'string' ? errObj : errObj?.message
    setError(msg || '되돌리기 중 오류가 발생했습니다')
  } finally {
    setRevertLoading(false)
  }
}

const handleFinalize = async () => {
  if (!result?.build_session_id) return
  setFinalizeLoading(true)
  setError(null)
  try {
    const response = await axios.post(`${API_BASE}/builds/${result.build_session_id}/finalize/`)
    if (response.data.success) {
      setResult(response.data.data)
      setSuccess('견적이 최종 확정되었습니다!')
    } else {
      const err = response.data.error
      setError(typeof err === 'string' ? err : err?.message || '확정 실패')
    }
  } catch (err: any) {
    const errObj = err.response?.data?.error
    const msg = typeof errObj === 'string' ? errObj : errObj?.message
    setError(msg || '확정 중 오류가 발생했습니다')
  } finally {
    setFinalizeLoading(false)
  }
}
  

  return (
    <div className="page">
      <h1>견적 생성</h1>
      <p style={{ color: '#888', marginBottom: '2rem' }}>
        예산과 게임, 선호도를 입력하여 최적의 PC 사양을 추천받으세요.
      </p>

      <form onSubmit={handleSubmit} className="build-form">
        <div className="form-group">
          <label>예산 (원)</label>
          <input
            type="number"
            className="form-input"
            placeholder="예: 1500000"
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
          />
        </div>

        <div className="form-group">
          <label>구동하고자 하는 게임 (자연어 검색)</label>
          <div className="game-search-container">
            <input
              type="text"
              className="form-input game-search-input"
              placeholder="게임 이름을 입력하세요 (예: ELDEN RING, 배틀그라운드)"
              value={gameQuery}
              onChange={(e) => {
                setGameQuery(e.target.value)
                setShowDropdown(true)
              }}
              onFocus={() => setShowDropdown(true)}
              onBlur={() => setTimeout(() => setShowDropdown(false), 200)}
              autoComplete="off"
            />
            {searchLoading && <span className="search-loading">검색 중...</span>}
          </div>

          {searchResults.length > 0 && showDropdown && (
            <div className="search-results-dropdown" style={{ display: 'block' }}>
              {searchResults.map((game) => {
                const proxyUrl = proxyImage(game.header_image)
                return (
                  <div
                    key={game.app_id}
                    className="search-result-item"
                    onClick={() => handleAddGame(game)}
                  >
                    {game.header_image ? (
                      <img 
                        src={proxyUrl} 
                        alt={game.title}
                        className="game-thumbnail"
                        crossOrigin="anonymous"
                        onError={(e) => {
                          e.currentTarget.style.display = 'none'
                        }}
                      />
                    ) : (
                      <div className="game-thumbnail-placeholder">
                        🎮
                      </div>
                    )}
                    <div className="result-info">
                      <div className="result-header">
                        <span className="result-title">{game.title}</span>
                        {game.release_date === 'DB 등록' && (
                          <span className="db-badge">DB 등록</span>
                        )}
                      </div>
                      <div className="result-meta">
                        <span className="result-platform">
                          {game.platforms.windows ? '🪟 Windows' : ''}
                          {game.platforms.mac ? ' 🍎 Mac' : ''}
                          {game.platforms.linux ? ' 🐧 Linux' : ''}
                        </span>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          )}

          {selectedGames.length > 0 && (
            <div className="selected-games">
              {selectedGames.map((game) => (
                <div key={game.app_id} className="selected-game">
                  <span>{game.title}</span>
                  <button type="button" onClick={() => handleRemoveGame(game.app_id)}>
                    ×
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="form-group">
          <label>PC 배치할 위치</label>
          <div className="radio-group">
            <label className={`radio-label ${location === 'desk_top' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="location"
                value="desk_top"
                checked={location === 'desk_top'}
                onChange={(e) => setLocation(e.target.value)}
              />
              책상 위
            </label>
            <label className={`radio-label ${location === 'desk_under' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="location"
                value="desk_under"
                checked={location === 'desk_under'}
                onChange={(e) => setLocation(e.target.value)}
              />
              책상 아래
            </label>
            <label className={`radio-label ${location === 'mini_pc' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="location"
                value="mini_pc"
                checked={location === 'mini_pc'}
                onChange={(e) => setLocation(e.target.value)}
              />
              미니 PC
            </label>
            <label className={`radio-label ${location === 'any' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="location"
                value="any"
                checked={location === 'any'}
                onChange={(e) => setLocation(e.target.value)}
              />
              상관 없음
            </label>
          </div>
        </div>

        <div className="form-group">
          <label>RGB 선호도</label>
          <div className="radio-group">
            <label className={`radio-label ${rgb === 'flashy' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="rgb"
                value="flashy"
                checked={rgb === 'flashy'}
                onChange={(e) => setRgb(e.target.value)}
              />
              화려
            </label>
            <label className={`radio-label ${rgb === 'none' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="rgb"
                value="none"
                checked={rgb === 'none'}
                onChange={(e) => setRgb(e.target.value)}
              />
              없음
            </label>
            <label className={`radio-label ${rgb === 'any' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="rgb"
                value="any"
                checked={rgb === 'any'}
                onChange={(e) => setRgb(e.target.value)}
              />
              상관없음
            </label>
          </div>
        </div>

        <div className="form-group">
          <label>냉각 옵션</label>
          <div className="radio-group">
            <label className={`radio-label ${cooling === 'water' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="cooling"
                value="water"
                checked={cooling === 'water'}
                onChange={(e) => setCooling(e.target.value)}
              />
              수랭
            </label>
            <label className={`radio-label ${cooling === 'air' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="cooling"
                value="air"
                checked={cooling === 'air'}
                onChange={(e) => setCooling(e.target.value)}
              />
              공랭
            </label>
          </div>
        </div>

        {error && <div className="error">{error}</div>}
        {diagnostics.length > 0 && (
          <div className="diagnostics-report">
            <h3>⚠️ 매칭 실패 원인</h3>
            <ul className="parts-list">
              {diagnostics.map((d) => (
                <li key={d.reason_code} className="part-item">
                  {d.reason_label} — <strong>{d.count}건</strong> 탈락
                </li>
              ))}
            </ul>
          </div>
        )}
        {success && <div className="success">{success}</div>}

        <button
          type="submit"
          className="submit-button"
          disabled={submitLoading || !budget || selectedGames.length === 0}
        >
          {submitLoading ? '생성 중...' : '견적 생성'}
        </button>
      </form>

      {result && (
        <div className="build-result">
          <h2>📊 생성된 견적</h2>
          <div className="result-section">
            <h3>예산</h3>
            <p>{result.budget_krw?.toLocaleString()} 원</p>
          </div>

          <div className="result-section">
            <h3>선택된 게임</h3>
            <ul className="parts-list">
              {selectedGames.map((game) => (
                <li key={game.app_id} className="part-item">
                  {game.title}
                </li>
              ))}
            </ul>
          </div>

          <div className="result-section">
            <h3>부품 목록</h3>
            <ul className="parts-list">
              {result.parts && Object.entries(result.parts).map(([type, part]: [string, any]) => (
                <li key={type} className="part-item">
                  <strong>{type}:</strong> {part?.name || '선택됨'}
                  {part?.price_krw && <span className="part-price">{part.price_krw.toLocaleString()} 원</span>}
                </li>
              ))}
            </ul>
          </div>

          <div className="result-section">
            <h3>총 비용</h3>
            <p className="total-price">{result.total_price_krw?.toLocaleString()} 원</p>
          </div>

          {result.explanation_text && (
          <div className="result-section">
            <h3>💬 AI 해설</h3>
            <p>{result.explanation_text}</p>
          </div>
        )}

        {result.negotiation_log && result.negotiation_log.length > 0 && (
          <div className="result-section">
            <h3>🔄 타협 내역</h3>
            <ul className="parts-list">
              {result.negotiation_log.map((log: any, i: number) => (
                <li key={i} className="part-item">
                  [{log.step}] {log.changed_part}: {log.from} → {log.to}
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="result-section" style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          <button
            type="button"
            className="submit-button"
            onClick={handleRevert}
            disabled={revertLoading || result.status === 'completed'}
          >
            {revertLoading ? '되돌리는 중...' : '↩️ 이전 견적으로 되돌리기'}
          </button>
          <button
            type="button"
            className="submit-button"
            onClick={handleFinalize}
            disabled={finalizeLoading || result.status === 'completed'}
          >
            {finalizeLoading ? '확정 중...' : '✅ 최종 확정'}
          </button>
        </div>

        {result.status === 'completed' && (
          <p style={{ color: '#4ade80' }}>✅ 이 견적은 최종 확정되었습니다.</p>
        )}

        {result.status === 'over_budget' && (
          <div className="result-section">
            <p style={{ color: '#f87171' }}>
              예산을 {result.shortfall_krw?.toLocaleString()}원 초과했습니다.
            </p>
            <button type="button" className="submit-button" onClick={handleNegotiate} disabled={negotiateLoading}>
              {negotiateLoading ? '조정 중...' : '예산에 맞춰 타협하기'}
            </button>
          </div>
        )}

        {result.status === 'under_budget' && (
          
          <div className="result-section">
            {result.action_taken === 'none' && result.message && (
              <p style={{ color: '#facc15' }}>ℹ️ {result.message}</p>
            )}
            <p style={{ color: '#4ade80' }}>
              예산이 {result.remaining_budget_krw?.toLocaleString()}원 남았습니다.
            </p>
            <p style={{ color: '#4ade80' }}>
              예산이 {result.remaining_budget_krw?.toLocaleString()}원 남았습니다.
            </p>
            <div className="form-group" style={{ maxWidth: '200px', marginBottom: '0.75rem' }}>
              <label>모니터 주사율</label>
              <select
                className="form-input"
                value={monitorHz}
                onChange={(e) => setMonitorHz(e.target.value)}
              >
                <option value="60">60Hz</option>
                <option value="144">144Hz</option>
                <option value="165">165Hz</option>
                <option value="240">240Hz</option>
              </select>
            </div>
            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
              <button type="button" className="submit-button" onClick={() => handleUpgrade('frame')} disabled={upgradeLoading}>
                {upgradeLoading ? '처리 중...' : 'GPU 업그레이드(프레임 개선)'}
              </button>
              <button type="button" className="submit-button" onClick={() => handleUpgrade('ram')} disabled={upgradeLoading}>
                RAM 용량 업그레이드
              </button>
              <button type="button" className="submit-button" onClick={() => handleUpgrade('storage')} disabled={upgradeLoading}>
                저장장치 용량 업그레이드
              </button>
            </div>
          </div>
        )}

        {result.compatibility_report && (
            <div className="result-section">
              <h3>🔧 부품 호환성 확인</h3>
              <ul className="parts-list">
                {result.compatibility_report.map((c: any) => (
                  <li key={c.condition} className="part-item">
                    <span style={{ color: c.compatible ? '#4ade80' : '#f87171' }}>
                      {c.compatible ? '✅' : '❌'}
                    </span>{' '}
                    <strong>{c.condition}</strong> ({c.parts}): {c.detail}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  )
}