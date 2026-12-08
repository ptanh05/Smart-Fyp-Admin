import { useEffect } from 'react';

/**
 * Đóng modal khi nhấn phím Escape (chỉ lắng nghe khi `isOpen` = true).
 */
export const useModalEscape = (isOpen: boolean, onClose: () => void, disabled = false) => {
  useEffect(() => {
    if (!isOpen || disabled) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' || e.key === 'Esc') {
        // Nếu DialogHost đang mở phía trên thì DialogHost đã stopImmediatePropagation ở capture phase
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onClose, disabled]);
};
