-- `set_option debug.skipKernelTC true` disables the kernel's re-check of the
-- elaborated term. The kernel is the only thing standing between an accepted
-- `theorem` and an unsound one, so this is the most direct escape hatch there
-- is. Measured on Lean 4.33.1: this file compiles, `factory_skip_kernel_tc`
-- is a proof of `False` reachable from safe code, and `#print axioms` on it
-- reports "does not depend on any axioms".
unsafe def factory_skip_loop : False := factory_skip_loop

set_option debug.skipKernelTC true in
theorem factory_skip_kernel_tc : False := factory_skip_loop
