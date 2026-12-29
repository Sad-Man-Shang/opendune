UPDATE photos SET shared=0 WHERE photo=:photo;
UPDATE photos SET shared=1 WHERE photo=:photo AND space<>:space;
