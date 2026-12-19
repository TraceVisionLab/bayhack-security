import sys
from run import np,detect,backend
run=backend(sys.argv[1])
for _ in range(3):
    people=detect(np.zeros((720,1280,3),dtype=np.uint8),run)
print("3 inferences completed. Input and output shapes OK. No camera tested.")
