import React from 'react';
import { useNavigate } from 'react-router-dom';
import { AdminLayout } from '../layout/AdminLayout';
import { useAdminAuth } from '../../auth/AdminAuthContext';
import './FeatureComingSoonPage.css';

interface FeatureComingSoonPageProps {
  featureName: string;
}

const ConstructionIcon: React.FC = () => (
  <svg
    className="utc-coming-soon__svg"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.85"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <rect x="2" y="6" width="20" height="8" rx="1.5" />
    <path d="M17 14v7" />
    <path d="M7 14v7" />
    <path d="M17 3v3" />
    <path d="M7 3v3" />
    <path d="M10 14 2.3 6.3" />
    <path d="m14 6 7.7 7.7" />
    <path d="m8 6 8 8" />
  </svg>
);

const ClockIcon: React.FC = () => (
  <svg
    className="utc-coming-soon__badge-icon"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2.1"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <circle cx="12" cy="12" r="10" />
    <polyline points="12 6 12 12 16 14" />
  </svg>
);

export const FeatureComingSoonPage: React.FC<FeatureComingSoonPageProps> = ({ featureName }) => {
  const navigate = useNavigate();
  const { userType } = useAdminAuth();
  const homePath = userType === 'academic_staff' ? '/academic-staff' : '/dashboard';

  return (
    <AdminLayout>
      <section className="utc-coming-soon-stage" aria-labelledby="coming-soon-heading">
        <div className="utc-coming-soon-card">
          <div className="utc-coming-soon-card__glow" aria-hidden="true" />

          <div className="utc-coming-soon__badge">
            <span className="utc-coming-soon__pulse" aria-hidden="true" />
            <ClockIcon />
            <span>COMING SOON</span>
          </div>

          <div className="utc-coming-soon__icon-wrap">
            <ConstructionIcon />
          </div>

          <p className="utc-coming-soon__module">{featureName}</p>

          <h2 id="coming-soon-heading" className="utc-coming-soon__title">
            Tính năng đang được phát triển
          </h2>

          <p className="utc-coming-soon__desc">
            Nhà phát triển đang hoàn thiện tính năng này. Vui lòng quay lại sau!
          </p>

          <div className="utc-coming-soon__divider" aria-hidden="true" />

          <button
            type="button"
            className="utc-coming-soon__back-btn"
            onClick={() => navigate(homePath)}
          >
            ← Quay lại Tổng Quan
          </button>
        </div>
      </section>
    </AdminLayout>
  );
};

export default FeatureComingSoonPage;
