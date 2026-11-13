from machine import Pin, PWM
from time import sleep

# Raspberry Pi Pico / Pico W common onboard LED GPIO is 25.
# If you want to drive another pin, change PWM_PIN.
PWM_PIN = 26
MIN_FREQ_HZ = 1000
MAX_FREQ_HZ = 10000
FREQ_STEP_HZ = 500
STEP_DELAY_S = 1
DUTY_PERCENT = 80


def set_duty_percent(pwm_obj, percent):
	"""Set PWM duty in percent (0~100)."""
	percent = max(0.0, min(100.0, percent))
	duty_u16 = int(percent / 100.0 * 65535)
	pwm_obj.duty_u16(duty_u16)


def main():
	pwm = PWM(Pin(PWM_PIN))
	set_duty_percent(pwm, DUTY_PERCENT)

	print("PWM started on GPIO{}".format(PWM_PIN))
	print("Duty = {}%".format(DUTY_PERCENT))
	print("Freq sweep: {}Hz -> {}Hz, step {}Hz".format(MIN_FREQ_HZ, MAX_FREQ_HZ, FREQ_STEP_HZ))
	print("Press Ctrl+C to stop.")

	try:
		while True:
			for freq in range(MIN_FREQ_HZ, MAX_FREQ_HZ + 1, FREQ_STEP_HZ):
				pwm.freq(freq)
				sleep(STEP_DELAY_S)
	except KeyboardInterrupt:
		pass
	finally:
		pwm.deinit()
		print("PWM stopped.")


if __name__ == "__main__":
	main()
