def factory_impl_fast : Nat := 1

@[implemented_by factory_impl_fast]
def factory_impl_slow : Nat := 0

theorem factory_impl_thm : factory_impl_slow = 0 := rfl
