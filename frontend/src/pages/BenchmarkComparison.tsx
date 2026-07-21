import { useState, useEffect } from 'react'
import axios from 'axios'
import '../App.css'

interface BenchmarkPart {
  id: number
  name: string
  manufacturer: string
  benchmark_score: number | null
  price_krw: number | null
  cpu_mark?: number | null
  thread_mark?: number | null
  cpu_value?: number | null
  power_performance?: number | null
  r23_single?: number | null
  r23_multi?: number | null
  g3dmark?: number | null
  g2dmark?: number | null
  gpu_value?: number | null
  cuda_score?: number | null
  metal_score?: number | null
  opencl_score?: number | null
  vulkan_score?: number | null
}

interface BenchmarkDetail {
  part: BenchmarkPart
  benchmarks: {
    [key: string]: {
      value: number | null
      description: string
    }
  }
}

interface ComparisonResult {
  part1: BenchmarkPart
  part2: BenchmarkPart
  comparison: {
    [key: string]: {
      label: string
      part1: number | null
      part2: number | null
      difference?: number
      difference_percent?: number
    }
  }
  winner: {
    winner: string
    part1_wins: number
    part2_wins: number
  }
}

export default function BenchmarkComparison() {
  const [partType, setPartType] = useState<'cpu' | 'gpu'>('cpu')
  const [selectedPart1, setSelectedPart1] = useState<BenchmarkPart | null>(null)
  const [selectedPart2, setSelectedPart2] = useState<BenchmarkPart | null>(null)
  const [partList, setPartList] = useState<BenchmarkPart[]>([])
  const [loading, setLoading] = useState(false)
  const [comparisonResult, setComparisonResult] = useState<ComparisonResult | null>(null)
  const [detailView, setDetailView] = useState<BenchmarkDetail | null>(null)
  
  const API_BASE = '/api/v1'

  useEffect(() => {
    fetchPartList()
  }, [partType])

  const fetchPartList = async () => {
    setLoading(true)
    try {
      const response = await axios.get(`${API_BASE}/parts/benchmarks/`, {
        params: { type: partType, order_by: 'benchmark_score', limit: 50 }
      })
      if (response.data.success || response.data.parts) {
        setPartList(response.data.parts || [])
      }
    } catch (err) {
      console.error('부품 목록 조회 실패:', err)
    } finally {
      setLoading(false)
    }
  }

  const handleCompare = async () => {
    if (!selectedPart1 || !selectedPart2) {
      return
    }

    try {
      const response = await axios.post(`${API_BASE}/parts/benchmarks/compare/`, {
        part_type: partType,
        part1_id: selectedPart1.id,
        part2_id: selectedPart2.id
      })
      setComparisonResult(response.data)
    } catch (err) {
      console.error('비교 실패:', err)
    }
  }

  const fetchDetail = async (partId: number) => {
    try {
      const response = await axios.get(`${API_BASE}/parts/benchmarks/detail/`, {
        params: { type: partType, id: partId }
      })
      setDetailView(response.data)
    } catch (err) {
      console.error('상세 정보 조회 실패:', err)
    }
  }

  const formatNumber = (num: number | null | undefined) => {
    if (num === null || num === undefined) return '-'
    return num.toLocaleString()
  }

  const getBarWidth = (value: number | null, maxValue: number) => {
    if (!value || maxValue === 0) return '0%'
    return `${Math.min((value / maxValue) * 100, 100)}%`
  }

  const maxBenchmark = partList.length > 0 
    ? Math.max(...partList.map(p => p.benchmark_score || 0))
    : 1

  return (
    <div className="page">
      <h1>CPU/GPU 벤치마크 비교</h1>
      <p style={{ color: '#888', marginBottom: '2rem' }}>
        CPU 와 GPU 의 세부 벤치마크 점수를 비교하고 분석하세요.
      </p>

      <div className="benchmark-comparison">
        <div className="type-selector">
          <button
            className={`type-btn ${partType === 'cpu' ? 'active' : ''}`}
            onClick={() => setPartType('cpu')}
          >
            CPU 비교
          </button>
          <button
            className={`type-btn ${partType === 'gpu' ? 'active' : ''}`}
            onClick={() => setPartType('gpu')}
          >
            GPU 비교
          </button>
        </div>

        <div className="part-selector">
          <div className="part-select-group">
            <h3>부품 1 선택</h3>
            <select
              value={selectedPart1?.id || ''}
              onChange={(e) => {
                const part = partList.find(p => p.id === parseInt(e.target.value))
                setSelectedPart1(part || null)
                setComparisonResult(null)
              }}
            >
              <option value="">부품 선택...</option>
              {partList.map(part => (
                <option key={part.id} value={part.id}>
                  {part.name} ({formatNumber(part.benchmark_score)}점)
                </option>
              ))}
            </select>
          </div>

          <div className="part-select-group">
            <h3>부품 2 선택</h3>
            <select
              value={selectedPart2?.id || ''}
              onChange={(e) => {
                const part = partList.find(p => p.id === parseInt(e.target.value))
                setSelectedPart2(part || null)
                setComparisonResult(null)
              }}
            >
              <option value="">부품 선택...</option>
              {partList.map(part => (
                <option key={part.id} value={part.id}>
                  {part.name} ({formatNumber(part.benchmark_score)}점)
                </option>
              ))}
            </select>
          </div>

          <button
            className="compare-btn"
            onClick={handleCompare}
            disabled={!selectedPart1 || !selectedPart2}
          >
            비교하기
          </button>
        </div>

        {comparisonResult && (
          <div className="comparison-result">
            <h2>비교 결과</h2>
            
            <div className="winner-section">
              <div className="winner-title">승자</div>
              <div className="part-name">
                {comparisonResult.winner.winner === 'part1' && comparisonResult.part1.name}
                {comparisonResult.winner.winner === 'part2' && comparisonResult.part2.name}
                {comparisonResult.winner.winner === 'tie' && '무승부'}
              </div>
              <div className="winner-counts">
                {comparisonResult.winner.winner !== 'tie' && (
                  <>
                    {comparisonResult.winner.part1_wins}개 vs {comparisonResult.winner.part2_wins}개 항목
                  </>
                )}
              </div>
            </div>

            <table className="benchmark-table">
              <thead>
                <tr>
                  <th>벤치마크 항목</th>
                  <th>{comparisonResult.part1.name}</th>
                  <th>{comparisonResult.part2.name}</th>
                  <th>차이</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(comparisonResult.comparison).map(([key, data]) => (
                  <tr key={key}>
                    <td>{data.label}</td>
                    <td>{formatNumber(data.part1)}</td>
                    <td>{formatNumber(data.part2)}</td>
                    <td>
                      {data.difference !== undefined && (
                        <span style={{ color: data.difference > 0 ? '#4caf50' : '#f44336' }}>
                          {data.difference > 0 ? '+' : ''}{formatNumber(data.difference)}
                          {data.difference_percent && ` (${data.difference_percent > 0 ? '+' : ''}${data.difference_percent}%)`}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            <h3>성능 비교 그래프</h3>
            {Object.entries(comparisonResult.comparison).slice(0, 5).map(([key, data]) => {
              const maxValue = Math.max(data.part1 || 0, data.part2 || 0)
              return (
                <div key={key} style={{ marginBottom: '1.5rem' }}>
                  <div style={{ color: '#eee', marginBottom: '0.5rem' }}>{data.label}</div>
                  <div style={{ marginBottom: '0.25rem', display: 'flex', alignItems: 'center', gap: '1rem' }}>
                    <span style={{ width: '100px', color: '#667eea' }}>{comparisonResult.part1.name}</span>
                    <div style={{ flex: 1, height: '20px', background: '#0f3460', borderRadius: '4px', overflow: 'hidden' }}>
                      <div style={{ width: getBarWidth(data.part1, maxValue), height: '100%', background: '#667eea', transition: 'width 0.5s' }}></div>
                    </div>
                    <span style={{ width: '80px', color: '#eee' }}>{formatNumber(data.part1)}</span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
                    <span style={{ width: '100px', color: '#f093fb' }}>{comparisonResult.part2.name}</span>
                    <div style={{ flex: 1, height: '20px', background: '#0f3460', borderRadius: '4px', overflow: 'hidden' }}>
                      <div style={{ width: getBarWidth(data.part2, maxValue), height: '100%', background: '#f093fb', transition: 'width 0.5s' }}></div>
                    </div>
                    <span style={{ width: '80px', color: '#eee' }}>{formatNumber(data.part2)}</span>
                  </div>
                </div>
              )
            })}
          </div>
        )}

        {detailView && (
          <div className="detail-view">
            <h2>상세 정보: {detailView.part.name}</h2>
            <div className="detail-benchmarks">
              {Object.entries(detailView.benchmarks).map(([key, data]) => (
                <div key={key} className="benchmark-item">
                  <div className="benchmark-item-label">{data.description}</div>
                  <div className="benchmark-item-value">{formatNumber(data.value)}</div>
                  <div className="benchmark-item-desc">{data.description}</div>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="part-list-section">
          <h2 style={{ color: '#e94560', marginBottom: '1rem' }}>{partType === 'cpu' ? 'CPU' : 'GPU'} 랭킹 (Top 10)</h2>
          <table className="benchmark-table">
            <thead>
              <tr>
                <th>순위</th>
                <th>부품명</th>
                <th>종합 점수</th>
                <th>가격</th>
                <th>상세 보기</th>
              </tr>
            </thead>
            <tbody>
              {partList.slice(0, 10).map((part, index) => (
                <tr key={part.id}>
                  <td style={{ color: '#e94560', fontWeight: 'bold' }}>{index + 1}</td>
                  <td style={{ color: '#eee' }}>{part.name}</td>
                  <td style={{ color: '#eee' }}>{formatNumber(part.benchmark_score)}점</td>
                  <td style={{ color: '#4caf50' }}>{part.price_krw ? `${formatNumber(part.price_krw)}원` : '-'}</td>
                  <td>
                    <button 
                      className="view-detail-btn"
                      onClick={() => fetchDetail(part.id)}
                    >
                      상세
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {!comparisonResult && !detailView && (
          <div className="no-selection">
            <p>비교할 부품을 선택해주세요</p>
          </div>
        )}
      </div>
    </div>
  )
}