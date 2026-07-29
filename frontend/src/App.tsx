import { Routes, Route, Link } from 'react-router-dom'
import BuildCreate from './pages/BuildCreate'
import OwnedPartsInput from './pages/OwnedPartsInput'
import OwnedPartsConfirm from './pages/OwnedPartsConfirm'
import BenchmarkComparison from './pages/BenchmarkComparison'
import './App.css'

function App() {
  return (
    <div className="app">
      <nav className="navbar">
        <div className="navbar-brand">
          <Link to="/">🎮 PC 사양 추천 시스템</Link>
        </div>
        <div className="navbar-links">
          <Link to="/">견적 생성</Link>
          <Link to="/owned-parts">보유 부품 견적</Link>
          <Link to="/benchmark">벤치마크 비교</Link>
          <a href="http://localhost:8000/api/docs/" target="_blank" rel="noopener noreferrer">
            API 문서
          </a>
        </div>
      </nav>
      
      <main className="main-content">
        <Routes>
          <Route path="/" element={<BuildCreate />} />
          <Route path="/owned-parts" element={<OwnedPartsInput />} />
          <Route path="/owned-parts/confirm" element={<OwnedPartsConfirm />} />
          <Route path="/benchmark" element={<BenchmarkComparison />} />
        </Routes>
      </main>
      
      <footer className="footer">
        <p>PC Recommender Backend - Django REST Framework</p>
      </footer>
    </div>
  )
}

export default App