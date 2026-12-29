UPDATE photos SET shared=0 WHERE space=:space AND label=:label AND photo<>:photo;
