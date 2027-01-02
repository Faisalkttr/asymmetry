from asymx.expectations import fcff, ev_state, joint_robustness
def test_fcff(): assert fcff(100,20,30,5)==85
def test_ev(): assert ev_state(100,50,20)["status"]=="EV_COMPLETE"; assert ev_state(100,None,20)["status"]=="EV_RESTRICTED"
def test_joint(): assert joint_robustness(10.65e9,2.07e9,0.342,96.4)=="ROBUST"
