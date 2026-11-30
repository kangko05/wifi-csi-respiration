from read_session import read_session

import numpy as np
import matplotlib.pyplot as plt

if __name__ == "__main__":
    s = read_session("20261116_150622_demo").stream("r1n2").after("인형 켬", 60)
    twin = s.to_window()

    print(twin.check().ok)

    times = s.clock
    csi = twin.csi
    amp = np.abs(csi)
    amplitudes = amp - amp.mean(axis=0)

    plt.plot(times, amplitudes)
    plt.show()
