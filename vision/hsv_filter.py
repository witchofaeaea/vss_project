import cv2
import numpy as np

# Eski HSV araliklari (geriye uyumluluk icin duruyor, artik kullanilmiyor)
LOWER_RED1 = np.array([0, 150, 150])
UPPER_RED1 = np.array([8, 255, 255])

LOWER_RED2 = np.array([172, 150, 150])
UPPER_RED2 = np.array([180, 255, 255])

# Lazer: kirmizi kanal parlak VE yesil/maviden en az biri belirgin sekilde dusuk.
# Mavi hedefin ustunde lazer eflatuna (kirmizi+mavi) kayar; eski dar ton araligi
# bunu kaciriyordu. Beyaz/gri (tum kanallar yuksek) ve mavi/yesil/siyah maskeye girmez.
R_MIN = 170
GAP_MIN = 90


def create_red_laser_mask(frame: np.ndarray) -> np.ndarray:
    b, g, r = cv2.split(frame)
    gap = cv2.subtract(r, cv2.min(g, b))  # uint8: negatif sonuc 0 olur
    return cv2.bitwise_and(cv2.inRange(r, R_MIN, 255), cv2.inRange(gap, GAP_MIN, 255))
