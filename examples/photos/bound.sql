UPDATE photos SET shared=0 WHERE space=:space AND photo=:photo AND shared=1;
