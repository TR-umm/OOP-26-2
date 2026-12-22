# OOP-26-2

Java 객체지향 프로그래밍 실습용 프로젝트입니다. `Circle`과 `Rectangle`은 크기를 내부 필드에 저장하고, 생성자에서 유효한 값인지 확인합니다. `Main`은 두 객체를 `Shape` 인터페이스로 다루며, 각 객체의 `area()` 구현을 호출합니다.

## 빌드 및 실행

JDK 21과 Maven 3.9 이상을 사용합니다. 저장소 루트에서 실행합니다.

```sh
mvn test
mvn package
java -jar target/oop-26-2-0.1.0-SNAPSHOT.jar
```

예제는 반지름이 2인 원과 가로 3, 세로 4인 직사각형의 면적을 순서대로 출력합니다.

```text
12.57
12.00
```

## 실습

`src/main/java/oop/practice`에 `Shape`를 구현하는 삼각형 클래스를 추가하고, `Main`의 도형 목록에 넣어 보세요. `src/test/java/oop/practice`에 면적 계산과 잘못된 크기 입력을 검증하는 테스트를 추가할 수 있습니다.
